"""
Teste do que o robô faz quando a CVM ou o Telegram não colaboram.

Rodar:  ./.venv/bin/python -m unittest test_falhas -v

Não usa rede: a CVM, o Telegram e as esperas são simulados.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cvm_telegram_bot as robo


def resposta(status, corpo):
    r = mock.Mock(status_code=status, text=json.dumps(corpo))
    r.json.return_value = corpo
    return r


OK = resposta(200, {"ok": True})
ERRO_400 = resposta(400, {"ok": False})


def limite(segundos):
    return resposta(429, {"ok": False, "parameters": {"retry_after": segundos}})


class EnvioTelegram(unittest.TestCase):
    ja_esperado = 0
    def enviar(self, *respostas):
        """Envia uma mensagem; devolve (resultado, nº de envios, esperas)."""
        with mock.patch.object(robo, "TELEGRAM_BOT_TOKEN", "t"), \
             mock.patch.object(robo, "TELEGRAM_CHAT_ID", "c"), \
             mock.patch.object(robo, "_espera_usada", self.ja_esperado), \
             mock.patch.object(robo.requests, "post", side_effect=respostas) as post, \
             mock.patch.object(robo.time, "sleep") as sleep:
            ok = robo.enviar_telegram("oi")
        return ok, post.call_count, [c.args[0] for c in sleep.call_args_list]

    def test_limite_espera_e_reenvia(self):
        self.assertEqual(self.enviar(limite(31), OK), (True, 2, [32]))

    def test_limite_persistente_desiste(self):
        self.assertEqual(self.enviar(limite(5), limite(5), limite(5)),
                         (False, 3, [6, 6]))

    def test_espera_longa_demais_nao_espera(self):
        self.assertEqual(self.enviar(limite(3600)), (False, 1, []))

    def test_teto_da_espera_somada(self):
        self.ja_esperado = 280     # 280 + 32 passa de TELEGRAM_ESPERA_TOTAL
        self.assertEqual(self.enviar(limite(31)), (False, 1, []))

    def test_limite_sem_prazo_espera_padrao(self):
        self.assertEqual(self.enviar(resposta(429, {"ok": False}), OK),
                         (True, 2, [31]))

    def test_outro_erro_nao_repete(self):
        self.assertEqual(self.enviar(ERRO_400), (False, 1, []))

    def test_queda_de_conexao_nao_repete(self):
        # A mensagem pode ter chegado: repetir na hora duplicaria o alerta.
        self.assertEqual(self.enviar(ConnectionError("reset")), (False, 1, []))


class SaidaDoRobo(unittest.TestCase):
    def rodar(self, estado, **coleta):
        """Roda main() com a coleta simulada; devolve (saída, estado, avisos)."""
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "estado.json"
            arquivo.write_text(json.dumps(estado), encoding="utf-8")
            with mock.patch.object(robo, "STATE_FILE", arquivo), \
                 mock.patch.object(robo, "LIMIAR_AVISO_RESERVA", 4), \
                 mock.patch.object(robo, "coletar_do_sre_resiliente", **coleta), \
                 mock.patch.object(robo, "enviar_telegram", return_value=True) as envio, \
                 mock.patch.object(robo.sys, "argv", ["robo"]):
                try:
                    robo.main()
                    saida = 0
                except SystemExit as exc:
                    saida = exc.code
            return saida, json.loads(arquivo.read_text(encoding="utf-8")), envio.call_count

    def test_cvm_fora_sai_com_75_e_guarda_a_contagem(self):
        saida, estado, avisos = self.rodar(
            {"ofertas": {"a": "analise"}}, side_effect=OSError("sem rota"))
        self.assertEqual((saida, avisos), (75, 0))
        self.assertEqual(estado["falhas_consecutivas"], 1)
        self.assertEqual(estado["ofertas"], {"a": "analise"})

    def test_quarta_falha_seguida_avisa(self):
        saida, _, avisos = self.rodar(
            {"ofertas": {}, "falhas_consecutivas": 3}, side_effect=OSError("x"))
        self.assertEqual((saida, avisos), (75, 1))

    def test_cvm_responde_sai_com_0_e_zera_a_contagem(self):
        saida, estado, avisos = self.rodar(
            {"ofertas": {}, "falhas_consecutivas": 3}, return_value=([], None))
        self.assertEqual((saida, avisos), (0, 0))
        self.assertEqual(estado["falhas_consecutivas"], 0)

    def test_primeira_execucao_sai_com_0(self):
        saida, _, _ = self.rodar(
            {"ofertas": {}, "primeira_execucao": True}, return_value=([], None))
        self.assertEqual(saida, 0)

    def test_com_novidade_envia_e_sai_com_0(self):
        oferta = robo.Oferta()
        oferta.processo, oferta.fase = "SRE/1/2026", robo.FASE_REGISTRADA
        with mock.patch.object(robo.time, "sleep"):
            saida, estado, envios = self.rodar(
                {"ofertas": {}}, return_value=([oferta], None))
        self.assertEqual((saida, envios), (0, 1))
        self.assertEqual(list(estado["ofertas"].values()), [robo.FASE_REGISTRADA])


if __name__ == "__main__":
    unittest.main()
