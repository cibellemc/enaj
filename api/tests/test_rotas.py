import json
import sqlite3

import pytest

from inscricoes import create_app, db


def test_opcoes_do_formulario(client):
    dados = client.get("/api/opcoes").get_json()
    assert dados["inscricoes_abertas"] is True
    assert len(dados["juntas"]) == 29
    assert dados["juntas"][0] == {"valor": "JUCEAC (Acre)", "sigla": "JUCEAC", "estado": "Acre"}
    assert [j["valor"] for j in dados["juntas"][-2:]] == ["Governo Federal", "Convidado"]
    assert dados["cargos"][-2:] == ["Convidado", "Acompanhante"]
    assert [t["valor"] for t in dados["transportes"]] == ["aereo", "terrestre"]
    assert len(dados["visita_pirenopolis"]) == 3


def test_inscricao_valida_gera_codigo_e_card(client, inscrever):
    resposta = inscrever()
    assert resposta.status_code == 201
    codigo = resposta.get_json()["codigo"]

    card = client.get(f"/api/inscricoes/{codigo}").get_json()["inscricao"]
    assert card["numero"] == 1
    assert card["nome"] == "Maria Silva"
    assert card["email"] == "maria@exemplo.com"
    assert card["cargo_exibicao"] == "Procurador"
    assert card["chegada_voo"] == "LA3456"
    assert card["saida_transporte"] == "terrestre"
    # Dados de voo não são gravados para o trecho terrestre
    assert card["saida_voo"] is None and card["saida_operadora"] is None


def test_cargo_outro_usa_o_texto_digitado(client, inscrever):
    codigo = inscrever(cargo="Outro", cargo_outro="Assessor de comunicação").get_json()["codigo"]
    card = client.get(f"/api/inscricoes/{codigo}").get_json()["inscricao"]
    assert card["cargo"] == "Outro"
    assert card["cargo_exibicao"] == "Assessor de comunicação"


@pytest.mark.parametrize(
    "campos, campo_com_erro",
    [
        ({"nome": "  "}, "nome"),
        ({"email": "sem-arroba"}, "email"),
        ({"junta": "XPTO"}, "junta"),
        ({"cargo": ""}, "cargo"),
        ({"cargo": "Rei"}, "cargo"),
        ({"cargo": "Outro", "cargo_outro": ""}, "cargo_outro"),
        ({"visita_pirenopolis": "talvez"}, "visita_pirenopolis"),
        ({"chegada_data": ""}, "chegada_data"),
        ({"chegada_data": "2025-12-01"}, "chegada_data"),
        ({"chegada_data": "31/11/2026"}, "chegada_data"),
        ({"chegada_transporte": "navio"}, "chegada_transporte"),
        ({"chegada_operadora": ""}, "chegada_operadora"),
        ({"chegada_horario": "25:00"}, "chegada_horario"),
        ({"saida_horario": ""}, "saida_horario"),
        ({"saida_data": "2026-11-29"}, "saida_data"),
    ],
)
def test_campos_invalidos(inscrever, campos, campo_com_erro):
    resposta = inscrever(**campos)
    assert resposta.status_code == 422
    assert campo_com_erro in resposta.get_json()["erros"]


def test_quem_ja_esta_em_goiania_nao_informa_viagem(client, inscrever):
    sem_viagem = {f"{t}_{c}": "" for t in ("chegada", "saida") for c in ("data", "transporte", "voo", "operadora", "horario")}
    resposta = inscrever(mora_em_goiania=True, **sem_viagem)
    assert resposta.status_code == 201

    card = client.get(f"/api/inscricoes/{resposta.get_json()['codigo']}").get_json()["inscricao"]
    assert card["mora_em_goiania"] is True
    assert card["chegada_data"] is None and card["saida_transporte"] is None


def test_quem_ja_esta_em_goiania_ignora_dados_de_viagem(client, inscrever):
    codigo = inscrever(mora_em_goiania=True).get_json()["codigo"]
    card = client.get(f"/api/inscricoes/{codigo}").get_json()["inscricao"]
    assert card["chegada_voo"] is None


def test_mora_em_goiania_precisa_ser_booleano(inscrever):
    # "sim" (texto) não vale como marcado: continua exigindo os dados de viagem
    resposta = inscrever(mora_em_goiania="sim", chegada_data="")
    assert resposta.status_code == 422


def test_numero_do_voo_e_opcional(client, inscrever):
    codigo = inscrever(chegada_voo="").get_json()["codigo"]
    card = client.get(f"/api/inscricoes/{codigo}").get_json()["inscricao"]
    assert card["chegada_voo"] is None
    assert card["chegada_operadora"] == "LATAM"


def test_terrestre_nao_exige_voo(inscrever):
    resposta = inscrever(chegada_transporte="terrestre", chegada_voo="", chegada_operadora="")
    assert resposta.status_code == 201


def test_corpo_que_nao_e_json(client):
    assert client.post("/api/inscricoes", data="x").status_code == 400


def test_email_repetido_ignorando_maiusculas(inscrever):
    inscrever()
    resposta = inscrever(email="maria@EXEMPLO.com")
    assert resposta.status_code == 409
    assert resposta.get_json()["ja_inscrito"] is True


def test_robo_e_descartado(inscrever):
    resposta = inscrever(email="robo@x.com", site="http://spam")
    assert resposta.status_code == 201
    assert "codigo" not in resposta.get_json()


def test_limite_conta_so_inscricoes_gravadas(client, inscrever):
    for _ in range(15):
        client.post("/api/inscricoes", json={})
    for i in range(10):
        assert inscrever(email=f"p{i}@x.com").status_code == 201
    assert inscrever(email="p11@x.com").status_code == 429


def test_codigo_invalido_ou_inexistente(client):
    assert client.get("/api/inscricoes/curto").status_code == 404
    assert client.get("/api/inscricoes/" + "A" * 24).status_code == 404


def test_acesso_pelo_email(client, inscrever):
    codigo = inscrever().get_json()["codigo"]

    resposta = client.post("/api/inscricoes/acesso", json={"email": "  MARIA@exemplo.com "})
    assert resposta.get_json()["codigo"] == codigo
    assert client.post("/api/inscricoes/acesso", json={"email": "ninguem@x.com"}).status_code == 404
    assert client.post("/api/inscricoes/acesso", json={"email": "invalido"}).status_code == 422


def test_limite_de_acessos(client):
    for _ in range(30):
        client.post("/api/inscricoes/acesso", json={"email": "x@x.com"})
    assert client.post("/api/inscricoes/acesso", json={"email": "x@x.com"}).status_code == 429


def criar_banco_versao_1(caminho, com_codigo=True):
    """Banco no formato anterior: inscrição do presidente com lista de integrantes."""
    with sqlite3.connect(caminho) as antigo:
        antigo.execute(
            "CREATE TABLE inscricoes (id INTEGER PRIMARY KEY AUTOINCREMENT, criado_em TEXT NOT NULL,"
            " nome_presidente TEXT NOT NULL, email TEXT NOT NULL, junta TEXT NOT NULL,"
            " integrantes TEXT NOT NULL, integrantes_outro TEXT, visita_pirenopolis TEXT NOT NULL"
            + (", codigo TEXT" if com_codigo else "") + ")"
        )
        linhas = [
            ("antigo@x.com", ["Procurador", "Presidente"], None),
            ("outro@x.com", [], "Assessoria"),
        ]
        for email, integrantes, outro in linhas:
            antigo.execute(
                "INSERT INTO inscricoes (criado_em, nome_presidente, email, junta, integrantes,"
                " integrantes_outro, visita_pirenopolis) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("2026-10-07T10:00:00+00:00", "Antigo", email, "JUCEPI (Piauí)",
                 json.dumps(integrantes), outro, "Não pretendo participar"),
            )


def test_migracao_da_versao_2(tmp_path):
    """Banco da versão 2 (sem a coluna mora_em_goiania) ganha a coluna."""
    caminho = tmp_path / "v2.db"
    with sqlite3.connect(caminho) as v2:
        v2.execute(
            "CREATE TABLE inscricoes (id INTEGER PRIMARY KEY AUTOINCREMENT, criado_em TEXT NOT NULL,"
            " nome TEXT NOT NULL, email TEXT NOT NULL, junta TEXT NOT NULL, cargo TEXT NOT NULL,"
            " cargo_outro TEXT, visita_pirenopolis TEXT NOT NULL,"
            " chegada_data TEXT, chegada_transporte TEXT, chegada_voo TEXT, chegada_operadora TEXT,"
            " chegada_horario TEXT, saida_data TEXT, saida_transporte TEXT, saida_voo TEXT,"
            " saida_operadora TEXT, saida_horario TEXT, codigo TEXT NOT NULL)"
        )
        v2.execute("INSERT INTO inscricoes (criado_em, nome, email, junta, cargo, visita_pirenopolis, codigo)"
                   " VALUES ('2026-10-07T10:00:00+00:00', 'V2', 'v2@x.com', 'JUCEPI (Piauí)', 'Convidado',"
                   " 'Não pretendo participar', 'codigo-antigo-0000000000')")
        v2.execute("PRAGMA user_version = 2")

    app = create_app(DB_PATH=str(caminho))
    with app.app_context():
        assert db.listar_inscricoes()[0]["mora_em_goiania"] is False


@pytest.mark.parametrize("com_codigo", [True, False])
def test_migracao_do_banco_antigo(tmp_path, com_codigo):
    caminho = tmp_path / "antigo.db"
    criar_banco_versao_1(caminho, com_codigo)

    app = create_app(DB_PATH=str(caminho))
    with app.app_context():
        inscricoes = db.listar_inscricoes()

    assert [i["nome"] for i in inscricoes] == ["Antigo", "Antigo"]
    assert inscricoes[0]["cargo_exibicao"] == "Procurador"
    assert (inscricoes[1]["cargo"], inscricoes[1]["cargo_exibicao"]) == ("Outro", "Assessoria")
    assert inscricoes[0]["chegada_data"] is None
    assert all(len(i["codigo"]) >= 24 for i in inscricoes)

    # Depois de migrado, o banco aceita inscrições novas normalmente
    resposta = app.test_client().post("/api/inscricoes", json={
        "nome": "Nova", "email": "nova@x.com", "junta": "JUCEPI (Piauí)", "cargo": "Convidado",
        "visita_pirenopolis": "Não pretendo participar",
        "chegada_data": "2026-12-01", "chegada_transporte": "terrestre", "chegada_horario": "08:00",
        "saida_data": "2026-12-03", "saida_transporte": "terrestre", "saida_horario": "18:00",
    })
    assert resposta.status_code == 201


@pytest.mark.parametrize("junta", ["Governo Federal", "Convidado"])
def test_inscricao_sem_junta_comercial(client, inscrever, junta):
    resposta = inscrever(junta=junta)
    assert resposta.status_code == 201


def test_inscricoes_encerradas_recusam_nova_inscricao(app, client, inscrever):
    codigo = inscrever().get_json()["codigo"]
    app.config["INSCRICOES_ABERTAS"] = False

    assert client.get("/api/opcoes").get_json()["inscricoes_abertas"] is False
    resposta = inscrever(email="outra@x.com")
    assert resposta.status_code == 403
    assert resposta.get_json()["encerradas"] is True
    # Quem já se inscreveu continua acessando o card
    assert client.post("/api/inscricoes/acesso", json={"email": "maria@exemplo.com"}).get_json()["codigo"] == codigo
    assert client.get(f"/api/inscricoes/{codigo}").status_code == 200
