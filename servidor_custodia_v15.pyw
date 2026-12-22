import base64
import hashlib
import http.server
import json
import os
import re
import socketserver
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime

os.chdir(os.path.dirname(os.path.abspath(__file__)))

PORTA = 8083
VERSAO_ATUAL = "15.0.0"
GITHUB_REPO = "josuescotthood-cloud/ESCRIBA---CADEIA-DE-CUST-DIA"
GITHUB_RAW_BASES = (
    f"https://raw.githubusercontent.com/{GITHUB_REPO}/main",
    f"https://raw.githubusercontent.com/{GITHUB_REPO}/master",
)

DB_FILE = "controle_custodia_pcrs.db"
if not os.path.exists(DB_FILE) and os.path.exists("controle_custodia_dpsjn.db"):
    DB_FILE = "controle_custodia_dpsjn.db"

CONFIG_DEFAULTS = {
    "delegacia_nome": "Delegacia de Polícia (Configurar Unidade)",
    "dpri_nome": "DPRI",
    "codigo_unidade": "000000",
}

_UPDATE_LOCK = threading.Lock()
_ULTIMO_STATUS_UPDATE = {
    "status": "nao_verificado",
    "versao_local": VERSAO_ATUAL,
    "versao_remota": "",
    "verificado_em": "",
}


def parse_versao(v_str):
    try:
        nums = [int(x) for x in re.findall(r"\d+", str(v_str or "0"))]
        while len(nums) < 3:
            nums.append(0)
        return tuple(nums[:3])
    except Exception:
        return (0, 0, 0)


def obter_versao_local():
    try:
        if os.path.exists("versao.json"):
            with open("versao.json", "r", encoding="utf-8") as f:
                dados = json.load(f)
                v = str(dados.get("versao") or "").strip()
                if v:
                    return v
    except Exception:
        pass
    return VERSAO_ATUAL


def baixar_bytes_github(caminho_relativo, base_preferida=None):
    bases = [base_preferida] if base_preferida else list(GITHUB_RAW_BASES)
    ts = int(time.time())
    ultimo_erro = None
    for base in bases:
        url = f"{base}/{caminho_relativo}?t={ts}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Escriba-Custodia-Updater/15.0",
                "Cache-Control": "no-cache",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                if resp.status == 200:
                    return resp.read(), base
        except Exception as exc:
            ultimo_erro = exc
    raise RuntimeError(str(ultimo_erro or "Falha ao baixar do GitHub"))


def validar_arquivo_baixado(nome, conteudo_bytes):
    if not conteudo_bytes:
        raise ValueError(f"Arquivo vazio: {nome}")
    nome_lower = nome.lower()
    if nome_lower.endswith(".html"):
        txt = conteudo_bytes.decode("utf-8", errors="strict")
        if "</html>" not in txt.lower():
            raise ValueError(f"HTML incompleto: {nome}")
    elif nome_lower.endswith((".py", ".pyw")):
        txt = conteudo_bytes.decode("utf-8", errors="strict")
        compile(txt, nome, "exec")
    elif nome_lower.endswith(".json"):
        json.loads(conteudo_bytes.decode("utf-8", errors="strict"))


def atualizar_inicializador_vbs(novo_servidor):
    try:
        vbs_path = os.path.join(os.getcwd(), "iniciar_oculto.vbs")
        if os.path.exists(vbs_path) and os.path.exists(novo_servidor):
            pyw = sys.executable
            if pyw.lower().endswith("python.exe"):
                cand = pyw[:-10] + "pythonw.exe"
                if os.path.exists(cand):
                    pyw = cand
            srv_abs = os.path.abspath(novo_servidor)
            pasta_abs = os.getcwd()
            with open(vbs_path, "w", encoding="utf-8") as f:
                f.write('Set WshShell = CreateObject("WScript.Shell")\r\n')
                f.write(f'WshShell.CurrentDirectory = "{pasta_abs}"\r\n')
                f.write(f'WshShell.Run """{pyw}"" ""{srv_abs}""", 0, False\r\n')
    except Exception:
        pass


def executar_atualizacao_github():
    global _ULTIMO_STATUS_UPDATE
    with _UPDATE_LOCK:
        v_local = obter_versao_local()
        agora = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        try:
            raw_ver, base_ok = baixar_bytes_github("versao.json")
            info_remota = json.loads(raw_ver.decode("utf-8"))
            v_remota = str(info_remota.get("versao") or "").strip()
            if not v_remota:
                raise ValueError("versao.json sem campo versao")

            if parse_versao(v_remota) <= parse_versao(v_local):
                _ULTIMO_STATUS_UPDATE = {
                    "status": "atualizado",
                    "versao_local": v_local,
                    "versao_remota": v_remota,
                    "verificado_em": agora,
                }
                return dict(_ULTIMO_STATUS_UPDATE)

            arquivos = info_remota.get("arquivos") or []
            baixados = []
            for arq in arquivos:
                nome = os.path.basename(str(arq).strip())
                if not nome or nome.lower().endswith(".db"):
                    continue
                dados, _ = baixar_bytes_github(nome, base_preferida=base_ok)
                validar_arquivo_baixado(nome, dados)
                tmp_path = nome + ".tmp_update"
                with open(tmp_path, "wb") as f:
                    f.write(dados)
                os.replace(tmp_path, nome)
                baixados.append(nome)

            with open("versao.json", "wb") as f:
                f.write(raw_ver)

            novo_srv = os.path.basename(str(info_remota.get("servidor") or "").strip())
            reiniciar = False
            if novo_srv and novo_srv in baixados and os.path.exists(novo_srv):
                atual_base = os.path.basename(os.path.abspath(__file__))
                if novo_srv != atual_base:
                    atualizar_inicializador_vbs(novo_srv)
                    reiniciar = True

            _ULTIMO_STATUS_UPDATE = {
                "status": "sucesso",
                "versao_local": v_remota,
                "versao_nova": v_remota,
                "versao_remota": v_remota,
                "arquivos_atualizados": baixados,
                "reiniciar_servidor": reiniciar,
                "novo_servidor": novo_srv if reiniciar else "",
                "verificado_em": agora,
            }
            return dict(_ULTIMO_STATUS_UPDATE)

        except Exception as exc:
            msg = str(exc)
            eh_rede = any(k in msg.lower() for k in ("urlopen", "timed out", "getaddrinfo", "name or service", "11001", "network"))
            _ULTIMO_STATUS_UPDATE = {
                "status": "offline" if eh_rede else "erro",
                "versao_local": v_local,
                "mensagem": msg,
                "verificado_em": agora,
            }
            return dict(_ULTIMO_STATUS_UPDATE)


def verificar_ao_iniciar():
    time.sleep(3)
    res = executar_atualizacao_github()
    if res.get("status") == "sucesso" and res.get("reiniciar_servidor") and res.get("novo_servidor"):
        try:
            subprocess.Popen([sys.executable, res["novo_servidor"]], cwd=os.getcwd())
            time.sleep(0.5)
            os._exit(0)
        except Exception:
            pass


def selecionar_html_inicial():
    try:
        if os.path.exists("versao.json"):
            with open("versao.json", "r", encoding="utf-8") as f:
                cand = os.path.basename(str(json.load(f).get("html") or "").strip())
                if cand and os.path.exists(cand):
                    return cand
    except Exception:
        pass

    paineis = []
    for arq in os.listdir("."):
        m = re.match(r"^painel_custodia_v(\d+)\.html$", arq, re.IGNORECASE)
        if m:
            paineis.append((int(m.group(1)), arq))
    if paineis:
        paineis.sort(key=lambda x: x[0], reverse=True)
        return paineis[0][1]

    for fallback in ("painel_custodia.html", "index.html"):
        if os.path.exists(fallback):
            return fallback
    return None


def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS vestigios (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        num_fav TEXT,
        ocorrencia TEXT,
        inquerito TEXT,
        processo TEXT,
        data_apreensao TEXT,
        proprietario TEXT,
        tipo_vestigio TEXT DEFAULT 'Dispositivo Móvel (Celular / Tablet)',
        descricao_item TEXT,
        imei_serie TEXT,
        hash_inicial TEXT DEFAULT '',
        lacre_atual TEXT,
        status_atual TEXT,
        peticionado_eproc TEXT,
        analisado_por TEXT,
        data_envio_extracao TEXT,
        data_retorno_extracao TEXT,
        responsavel_inicial TEXT DEFAULT '',
        observacoes TEXT,
        justificativa_eproc TEXT DEFAULT ''
    )''')

    c.execute("PRAGMA table_info(vestigios)")
    cols_vestigios = [r[1] for r in c.fetchall()]
    if "tipo_vestigio" not in cols_vestigios:
        c.execute("ALTER TABLE vestigios ADD COLUMN tipo_vestigio TEXT DEFAULT 'Dispositivo Móvel (Celular / Tablet)'")
    if "hash_inicial" not in cols_vestigios:
        c.execute("ALTER TABLE vestigios ADD COLUMN hash_inicial TEXT DEFAULT ''")
    if "justificativa_eproc" not in cols_vestigios:
        c.execute("ALTER TABLE vestigios ADD COLUMN justificativa_eproc TEXT DEFAULT ''")
    if "responsavel_inicial" not in cols_vestigios:
        c.execute("ALTER TABLE vestigios ADD COLUMN responsavel_inicial TEXT DEFAULT ''")

    c.execute('''CREATE TABLE IF NOT EXISTS movimentacoes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vestigio_id INTEGER,
        data_hora TEXT,
        tipo_evento TEXT,
        local_destino TEXT,
        lacre_rompido TEXT,
        novo_lacre TEXT,
        justificativa TEXT,
        responsavel TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS anexos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vestigio_id INTEGER,
        nome_arquivo TEXT,
        tipo_mime TEXT,
        conteudo_base64 TEXT,
        data_upload TEXT,
        hash_sha256 TEXT DEFAULT '',
        origem_evidencia TEXT DEFAULT ''
    )''')

    c.execute("PRAGMA table_info(anexos)")
    cols_anexos = [r[1] for r in c.fetchall()]
    if "hash_sha256" not in cols_anexos:
        c.execute("ALTER TABLE anexos ADD COLUMN hash_sha256 TEXT DEFAULT ''")
    if "origem_evidencia" not in cols_anexos:
        c.execute("ALTER TABLE anexos ADD COLUMN origem_evidencia TEXT DEFAULT ''")

    c.execute('''CREATE TABLE IF NOT EXISTS analistas (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        cargo TEXT,
        nome TEXT
    )''')
    c.execute('''CREATE TABLE IF NOT EXISTS config (
        chave TEXT PRIMARY KEY,
        valor TEXT
    )''')
    conn.commit()
    conn.close()


def ler_config_unidade(c):
    c.execute("SELECT chave, valor FROM config")
    mapa = {row[0]: row[1] for row in c.fetchall()}
    return {
        "delegacia_nome": (mapa.get("delegacia_nome") or CONFIG_DEFAULTS["delegacia_nome"]).strip(),
        "dpri_nome": (mapa.get("dpri_nome") or CONFIG_DEFAULTS["dpri_nome"]).strip(),
        "codigo_unidade": (mapa.get("codigo_unidade") or CONFIG_DEFAULTS["codigo_unidade"]).strip(),
    }, mapa.get("logo", ""), mapa.get("bandeira", "")


def calcular_sha256_base64(conteudo_base64):
    try:
        raw_b64 = str(conteudo_base64 or "")
        if "," in raw_b64:
            raw_b64 = raw_b64.split(",", 1)[1]
        raw_bytes = base64.b64decode(raw_b64)
        return hashlib.sha256(raw_bytes).hexdigest()
    except Exception:
        return ""


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        rota = self.path.split("?", 1)[0]
        if rota == "/":
            html_sel = selecionar_html_inicial()
            if html_sel:
                self.path = "/" + html_sel
            return super().do_GET()

        elif rota == "/api/versao":
            self.responder_json({
                "versao_local": obter_versao_local(),
                "repo_github": GITHUB_REPO,
                "ultimo_check": _ULTIMO_STATUS_UPDATE,
            })

        elif rota == "/api/tudo":
            conn = sqlite3.connect(DB_FILE)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute("SELECT * FROM vestigios ORDER BY id DESC")
            vestigios = [dict(r) for r in c.fetchall()]
            c.execute("SELECT * FROM movimentacoes ORDER BY data_hora ASC, id ASC")
            movs = [dict(r) for r in c.fetchall()]
            c.execute(
                "SELECT id, vestigio_id, nome_arquivo, tipo_mime, data_upload, "
                "COALESCE(hash_sha256, '') AS hash_sha256, "
                "COALESCE(origem_evidencia, '') AS origem_evidencia "
                "FROM anexos ORDER BY id ASC"
            )
            anexos_meta = [dict(r) for r in c.fetchall()]
            c.execute("SELECT * FROM analistas ORDER BY id ASC")
            analistas = [dict(r) for r in c.fetchall()]

            cfg_unidade, logo, bandeira = ler_config_unidade(c)
            cod_unidade = cfg_unidade["codigo_unidade"]

            ano_atual = datetime.now().year
            maior = 0
            for v in vestigios:
                nf = str(v.get("num_fav", ""))
                if f"/{ano_atual}/" in nf or nf.endswith(f"/{ano_atual}"):
                    try:
                        parte_num = int(nf.replace("FAV", "").strip().split("/").pop(0))
                        if parte_num > maior:
                            maior = parte_num
                    except Exception:
                        pass
            proxima_fav = f"{maior + 1:04d}/{ano_atual}/{cod_unidade}"

            conn.close()
            self.responder_json({
                "vestigios": vestigios,
                "movimentacoes": movs,
                "anexos": anexos_meta,
                "analistas": analistas,
                "logo": logo,
                "bandeira": bandeira,
                "config_geral": cfg_unidade,
                "proxima_fav": proxima_fav,
                "versao_servidor": obter_versao_local(),
            })

        elif rota.startswith("/api/anexos_completos/"):
            vid = rota.split("/").pop()
            conn = sqlite3.connect(DB_FILE)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute("SELECT * FROM anexos WHERE vestigio_id=? ORDER BY id ASC", (vid,))
            rows = [dict(r) for r in c.fetchall()]
            conn.close()
            self.responder_json({"anexos": rows})

        else:
            return super().do_GET()

    def do_POST(self):
        rota = self.path.split("?", 1)[0]
        if rota == "/api/atualizar":
            res = executar_atualizacao_github()
            self.responder_json(res)
            if res.get("status") == "sucesso" and res.get("reiniciar_servidor") and res.get("novo_servidor"):
                def _reiniciar():
                    time.sleep(0.8)
                    try:
                        subprocess.Popen([sys.executable, res["novo_servidor"]], cwd=os.getcwd())
                        time.sleep(0.3)
                        os._exit(0)
                    except Exception:
                        pass
                threading.Thread(target=_reiniciar, daemon=True).start()
            return

        try:
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            body = json.loads(raw_body)
        except Exception as exc:
            self.responder_json({"status": "erro", "mensagem": str(exc)}, status=400)
            return

        conn = sqlite3.connect(DB_FILE)
        c = conn.cursor()
        resposta_extra = {}

        try:
            if rota == "/api/vestigio/salvar":
                ano_atual = datetime.now().year
                cfg_unidade, _, _ = ler_config_unidade(c)
                cod_unidade = cfg_unidade["codigo_unidade"]
                tipo_v = body.get("tipo_vestigio", "Dispositivo Móvel (Celular / Tablet)")
                hash_ini = str(body.get("hash_inicial", "") or "").strip().lower()

                if body.get("id"):
                    c.execute("SELECT num_fav, analisado_por FROM vestigios WHERE id=?", (body["id"],))
                    row_ant = c.fetchone()
                    fav_final = row_ant[0] if row_ant else body.get("num_fav", "")
                    analista_ant = row_ant[1] if row_ant else ""
                    analista_novo = body.get("analisado_por", "").strip()

                    c.execute(
                        '''UPDATE vestigios SET num_fav=?, ocorrencia=?, inquerito=?, processo=?, data_apreensao=?,
                           proprietario=?, tipo_vestigio=?, descricao_item=?, imei_serie=?, hash_inicial=?,
                           lacre_atual=?, status_atual=?, peticionado_eproc=?, responsavel_inicial=?, analisado_por=?,
                           data_envio_extracao=?, data_retorno_extracao=?, observacoes=?, justificativa_eproc=? WHERE id=?''',
                        (
                            fav_final,
                            body.get("ocorrencia", ""),
                            body.get("inquerito", ""),
                            body.get("processo", ""),
                            body.get("data_apreensao", ""),
                            body.get("proprietario", ""),
                            tipo_v,
                            body.get("descricao_item", ""),
                            body.get("imei_serie", ""),
                            hash_ini,
                            body.get("lacre_atual", ""),
                            body.get("status_atual", ""),
                            body.get("peticionado_eproc", ""),
                            body.get("responsavel_inicial", ""),
                            analista_novo,
                            body.get("data_envio_extracao", ""),
                            body.get("data_retorno_extracao", ""),
                            body.get("observacoes", ""),
                            body.get("justificativa_eproc", ""),
                            body["id"],
                        ),
                    )
                    resposta_extra["id"] = body["id"]

                    if analista_novo and analista_novo != analista_ant:
                        agora_fmt = datetime.now().strftime("%Y-%m-%dT%H:%M")
                        c.execute(
                            '''INSERT INTO movimentacoes
                               (vestigio_id, data_hora, tipo_evento, local_destino, lacre_rompido, novo_lacre, justificativa, responsavel)
                               VALUES (?,?,?,?,?,?,?,?)''',
                            (
                                body["id"],
                                agora_fmt,
                                "Análise de Dados Extraídos",
                                "Delegacia de Polícia",
                                "-",
                                body.get("lacre_atual", "-"),
                                "Análise atribuída/realizada via edição da ficha.",
                                analista_novo,
                            ),
                        )
                else:
                    c.execute("SELECT num_fav FROM vestigios WHERE num_fav LIKE ?", (f"%/{ano_atual}/%",))
                    maior = 0
                    for row in c.fetchall():
                        try:
                            val_str = str(row[0]).replace("FAV", "").strip()
                            parte_num = int(val_str.split("/").pop(0))
                            if parte_num > maior:
                                maior = parte_num
                        except Exception:
                            pass
                    fav_final = f"{maior + 1:04d}/{ano_atual}/{cod_unidade}"

                    c.execute(
                        '''INSERT INTO vestigios
                           (num_fav, ocorrencia, inquerito, processo, data_apreensao, proprietario, tipo_vestigio,
                            descricao_item, imei_serie, hash_inicial, lacre_atual, status_atual, peticionado_eproc,
                            responsavel_inicial, analisado_por, data_envio_extracao, data_retorno_extracao, observacoes, justificativa_eproc)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (
                            fav_final,
                            body.get("ocorrencia", ""),
                            body.get("inquerito", ""),
                            body.get("processo", ""),
                            body.get("data_apreensao", ""),
                            body.get("proprietario", ""),
                            tipo_v,
                            body.get("descricao_item", ""),
                            body.get("imei_serie", ""),
                            hash_ini,
                            body.get("lacre_atual", ""),
                            body.get("status_atual", ""),
                            body.get("peticionado_eproc", ""),
                            body.get("responsavel_inicial", ""),
                            body.get("analisado_por", ""),
                            body.get("data_envio_extracao", ""),
                            body.get("data_retorno_extracao", ""),
                            body.get("observacoes", ""),
                            body.get("justificativa_eproc", ""),
                        ),
                    )
                    novo_id = c.lastrowid
                    resposta_extra["id"] = novo_id
                    just_ini = "Recebimento inicial e lacração do vestígio."
                    if hash_ini:
                        just_ini += f" Hash SHA-256 inicial: {hash_ini}"
                    c.execute(
                        '''INSERT INTO movimentacoes
                           (vestigio_id, data_hora, tipo_evento, local_destino, lacre_rompido, novo_lacre, justificativa, responsavel)
                           VALUES (?,?,?,?,?,?,?,?)''',
                        (
                            novo_id,
                            body.get("data_apreensao", ""),
                            "Apreensão / Coleta e Abertura de FAV",
                            "Delegacia de Polícia",
                            "-",
                            body.get("lacre_atual", "-") or "-",
                            just_ini,
                            body.get("responsavel_inicial", "Cartório"),
                        ),
                    )

            elif rota == "/api/movimentacao/salvar":
                if body.get("id"):
                    c.execute(
                        '''UPDATE movimentacoes SET data_hora=?, tipo_evento=?, local_destino=?,
                           lacre_rompido=?, novo_lacre=?, justificativa=?, responsavel=? WHERE id=?''',
                        (
                            body.get("data_hora", ""),
                            body.get("tipo_evento", ""),
                            body.get("local_destino", ""),
                            body.get("lacre_rompido", "-"),
                            body.get("novo_lacre", "-"),
                            body.get("justificativa", ""),
                            body.get("responsavel", ""),
                            body["id"],
                        ),
                    )
                else:
                    c.execute(
                        '''INSERT INTO movimentacoes
                           (vestigio_id, data_hora, tipo_evento, local_destino, lacre_rompido, novo_lacre, justificativa, responsavel)
                           VALUES (?,?,?,?,?,?,?,?)''',
                        (
                            body["vestigio_id"],
                            body.get("data_hora", ""),
                            body.get("tipo_evento", ""),
                            body.get("local_destino", ""),
                            body.get("lacre_rompido", "-"),
                            body.get("novo_lacre", "-"),
                            body.get("justificativa", ""),
                            body.get("responsavel", ""),
                        ),
                    )
                novo_lacre = (body.get("novo_lacre") or "").strip()
                if novo_lacre and novo_lacre != "-":
                    c.execute("UPDATE vestigios SET lacre_atual=? WHERE id=?", (novo_lacre, body["vestigio_id"]))
                ev_mov = (body.get("tipo_evento") or "").strip()
                if ev_mov in ("Concluído Peticionado eprocado", "Entregue no Fórum", "Concluído/Peticionado"):
                    c.execute("UPDATE vestigios SET status_atual=? WHERE id=?", (ev_mov, body["vestigio_id"]))
                elif ev_mov == "Análise de Dados Extraídos":
                    resp_m = (body.get("responsavel") or "").strip()
                    if resp_m:
                        c.execute("UPDATE vestigios SET status_atual=?, analisado_por=? WHERE id=?", ("Analisado", resp_m, body["vestigio_id"]))
                    else:
                        c.execute("UPDATE vestigios SET status_atual=? WHERE id=?", ("Analisado", body["vestigio_id"]))

            elif rota == "/api/anexo/hash":
                resposta_extra["hash_sha256"] = calcular_sha256_base64(body.get("conteudo_base64", ""))

            elif rota == "/api/anexo/salvar":
                hash_calc = calcular_sha256_base64(body.get("conteudo_base64", ""))
                hash_final = hash_calc or str(body.get("hash_sha256", "")).strip().lower()
                origem = str(body.get("origem_evidencia", "")).strip()
                c.execute(
                    '''INSERT INTO anexos
                       (vestigio_id, nome_arquivo, tipo_mime, conteudo_base64, data_upload, hash_sha256, origem_evidencia)
                       VALUES (?,?,?,?,?,?,?)''',
                    (
                        body["vestigio_id"],
                        body["nome_arquivo"],
                        body.get("tipo_mime", "application/octet-stream"),
                        body["conteudo_base64"],
                        datetime.now().strftime("%Y-%m-%d %H:%M"),
                        hash_final,
                        origem,
                    ),
                )
                resposta_extra["hash_sha256"] = hash_final

            elif rota == "/api/analista/salvar":
                c.execute("INSERT INTO analistas (cargo, nome) VALUES (?, ?)", (body["cargo"], body["nome"]))

            elif rota == "/api/excluir":
                tabela = body["tabela"]
                if tabela == "vestigios":
                    c.execute("DELETE FROM movimentacoes WHERE vestigio_id=?", (body["id"],))
                    c.execute("DELETE FROM anexos WHERE vestigio_id=?", (body["id"],))
                    c.execute("DELETE FROM vestigios WHERE id=?", (body["id"],))
                elif tabela in ("movimentacoes", "anexos", "analistas"):
                    c.execute(f"DELETE FROM {tabela} WHERE id=?", (body["id"],))

            elif rota == "/api/importar_backup":
                dados = body.get("dados", {})
                for v in dados.get("vestigios", ()):
                    c.execute(
                        '''INSERT INTO vestigios
                           (num_fav, ocorrencia, inquerito, processo, data_apreensao, proprietario, tipo_vestigio,
                            descricao_item, imei_serie, hash_inicial, lacre_atual, status_atual, peticionado_eproc,
                            analisado_por, data_envio_extracao, data_retorno_extracao, observacoes, justificativa_eproc)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (
                            v.get("num_fav", ""),
                            v.get("ocorrencia", ""),
                            v.get("inquerito", ""),
                            v.get("processo", ""),
                            v.get("data_apreensao", ""),
                            v.get("proprietario", ""),
                            v.get("tipo_vestigio", "Dispositivo Móvel (Celular / Tablet)"),
                            v.get("descricao_item", ""),
                            v.get("imei_serie", ""),
                            v.get("hash_inicial", ""),
                            v.get("lacre_atual", ""),
                            v.get("status_atual", ""),
                            v.get("peticionado_eproc", ""),
                            v.get("analisado_por", ""),
                            v.get("data_envio_extracao", ""),
                            v.get("data_retorno_extracao", ""),
                            v.get("observacoes", ""),
                            v.get("justificativa_eproc", ""),
                        ),
                    )

            elif rota == "/api/logo":
                c.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('logo', ?)", (body.get("logo", ""),))

            elif rota == "/api/bandeira":
                c.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES ('bandeira', ?)", (body.get("bandeira", ""),))

            elif rota == "/api/config/salvar":
                for chave in ("delegacia_nome", "dpri_nome", "codigo_unidade"):
                    if chave in body:
                        val = str(body[chave] or "").strip() or CONFIG_DEFAULTS[chave]
                        c.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)", (chave, val))

            conn.commit()
            conn.close()
            res = {"status": "ok"}
            res.update(resposta_extra)
            self.responder_json(res)
        except Exception as exc:
            conn.close()
            self.responder_json({"status": "erro", "mensagem": str(exc)}, status=500)

    def responder_json(self, dados, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(json.dumps(dados).encode("utf-8"))


class ReusableThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True


init_db()
threading.Thread(target=verificar_ao_iniciar, daemon=True).start()
with ReusableThreadingTCPServer(("0.0.0.0", PORTA), Handler) as httpd:
    httpd.serve_forever()
