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
import io
import urllib.request
import zipfile
from datetime import datetime

os.chdir(os.path.dirname(os.path.abspath(__file__)))

def _obter_porta(padrao):
    for i, arg in enumerate(sys.argv[1:], start=1):
        if arg == "--porta" and i + 1 < len(sys.argv):
            try:
                return int(sys.argv[i + 1])
            except Exception:
                pass
        elif arg.isdigit():
            return int(arg)
    env_p = os.environ.get("ESCRIBA_PORTA", "").strip()
    if env_p.isdigit():
        return int(env_p)
    return padrao

PORTA = _obter_porta(8083)
VERSAO_ATUAL = "15.4.6"
GITHUB_REPO = "josuescotthood-cloud/ESCRIBA---CADEIA-DE-CUST-DIA"
GITHUB_RAW_BASES = (
    f"https://raw.githubusercontent.com/{GITHUB_REPO}/main",
    f"https://raw.githubusercontent.com/{GITHUB_REPO}/master",
)

def _pasta_gravavel(pasta):
    try:
        teste = os.path.join(pasta, f".escriba_write_test_{os.getpid()}")
        with open(teste, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(teste)
        return True
    except Exception:
        return False


def _resolver_db_file(nome_db, nome_legado=None):
    pasta_app = os.getcwd()
    escolhido = nome_db
    if nome_legado and not os.path.exists(os.path.join(pasta_app, nome_db)) and os.path.exists(os.path.join(pasta_app, nome_legado)):
        escolhido = nome_legado
    if _pasta_gravavel(pasta_app):
        return escolhido
    data_dir = os.environ.get("ESCRIBA_DATA_DIR", "").strip()
    if not data_dir:
        base_local = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        data_dir = os.path.join(base_local, "ESCRIBA_HUB", "dados", os.path.basename(pasta_app))
    os.makedirs(data_dir, exist_ok=True)
    dest_db = os.path.join(data_dir, escolhido)
    origem_db = os.path.join(pasta_app, escolhido)
    if not os.path.exists(dest_db) and os.path.exists(origem_db):
        try:
            import shutil
            shutil.copy2(origem_db, dest_db)
        except Exception:
            pass
    return dest_db

DB_FILE = _resolver_db_file("controle_custodia_pcrs.db", "controle_custodia_dpsjn.db")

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
    conn = sqlite3.connect(DB_FILE, timeout=15.0)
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
        tecnica_coleta TEXT DEFAULT '',
        dispositivo_origem TEXT DEFAULT '',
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
    if "tecnica_coleta" not in cols_vestigios:
        c.execute("ALTER TABLE vestigios ADD COLUMN tecnica_coleta TEXT DEFAULT ''")
    if "dispositivo_origem" not in cols_vestigios:
        c.execute("ALTER TABLE vestigios ADD COLUMN dispositivo_origem TEXT DEFAULT ''")
    if "origem_juridica" not in cols_vestigios:
        c.execute("ALTER TABLE vestigios ADD COLUMN origem_juridica TEXT DEFAULT ''")
    if "ferramenta_coleta" not in cols_vestigios:
        c.execute("ALTER TABLE vestigios ADD COLUMN ferramenta_coleta TEXT DEFAULT ''")

    c.execute('''CREATE TABLE IF NOT EXISTS movimentacoes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        vestigio_id INTEGER,
        data_hora TEXT,
        tipo_evento TEXT,
        local_destino TEXT,
        lacre_rompido TEXT,
        novo_lacre TEXT,
        justificativa TEXT,
        responsavel TEXT,
        etapa_cpp TEXT DEFAULT '',
        quem_entregou TEXT DEFAULT '',
        quem_recebeu TEXT DEFAULT '',
        matricula_funcional TEXT DEFAULT '',
        estado_lacre TEXT DEFAULT '',
        condicao_dispositivo TEXT DEFAULT '',
        hash_anterior TEXT DEFAULT '',
        hash_registro TEXT DEFAULT '',
        retificado_em TEXT DEFAULT ''
    )''')
    c.execute("PRAGMA table_info(movimentacoes)")
    cols_mov = [r[1] for r in c.fetchall()]
    for col_m in (
        "etapa_cpp", "quem_entregou", "quem_recebeu", "matricula_funcional",
        "estado_lacre", "condicao_dispositivo", "hash_anterior", "hash_registro", "retificado_em"
    ):
        if col_m not in cols_mov:
            c.execute(f"ALTER TABLE movimentacoes ADD COLUMN {col_m} TEXT DEFAULT ''")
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
    if "metadados_json" not in cols_anexos:
        c.execute("ALTER TABLE anexos ADD COLUMN metadados_json TEXT DEFAULT ''")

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



def calcular_hash_cadeia(hash_anterior, vestigio_id, data_hora, tipo_evento, etapa_cpp, responsavel, justificativa):
    base = f"{hash_anterior}|{vestigio_id}|{data_hora}|{tipo_evento}|{etapa_cpp}|{responsavel}|{justificativa}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest().lower()


def obter_ultimo_hash_cadeia(c, vestigio_id):
    c.execute(
        "SELECT hash_registro FROM movimentacoes WHERE vestigio_id=? AND COALESCE(hash_registro, '') != '' ORDER BY id DESC LIMIT 1",
        (vestigio_id,),
    )
    row = c.fetchone()
    return row[0] if row else "GENESIS-FAV"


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
            conn = sqlite3.connect(DB_FILE, timeout=15.0)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute("SELECT * FROM vestigios ORDER BY id DESC")
            vestigios = [dict(r) for r in c.fetchall()]
            c.execute("SELECT * FROM movimentacoes ORDER BY data_hora ASC, id ASC")
            movs = [dict(r) for r in c.fetchall()]
            c.execute(
                "SELECT id, vestigio_id, nome_arquivo, tipo_mime, data_upload, "
                "COALESCE(hash_sha256, '') AS hash_sha256, "
                "COALESCE(origem_evidencia, '') AS origem_evidencia, "
                "COALESCE(metadados_json, '') AS metadados_json "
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

        elif rota.startswith("/api/fav/validar_hashchain/"):
            vid = rota.split("/").pop()
            conn = sqlite3.connect(DB_FILE, timeout=15.0)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute("SELECT * FROM movimentacoes WHERE vestigio_id=? ORDER BY id ASC", (vid,))
            movs = [dict(r) for r in c.fetchall()]
            conn.close()
            anterior_esperado = "GENESIS-FAV"
            encadeadas = 0
            sem_chain = 0
            divergencias = []
            for m in movs:
                h_reg = (m.get("hash_registro") or "").strip()
                if not h_reg:
                    sem_chain += 1
                    continue
                encadeadas += 1
                esperado = calcular_hash_cadeia(
                    anterior_esperado,
                    m.get("vestigio_id"),
                    m.get("data_hora", ""),
                    m.get("tipo_evento", ""),
                    m.get("etapa_cpp", ""),
                    m.get("responsavel", ""),
                    m.get("justificativa", ""),
                )
                if (m.get("hash_anterior") or "") != anterior_esperado or h_reg != esperado:
                    divergencias.append(f"Movimentação #{m.get('id')} ({m.get('tipo_evento', '-')})")
                anterior_esperado = h_reg
            self.responder_json({
                "status": "ok",
                "integro": len(divergencias) == 0,
                "total_movs": len(movs),
                "total_encadeadas": encadeadas,
                "sem_hashchain": sem_chain,
                "divergencias": divergencias,
                "ultimo_hash": anterior_esperado,
                "verificado_em_local": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            })

        elif rota.startswith("/api/anexos_completos/"):
            vid = rota.split("/").pop()
            conn = sqlite3.connect(DB_FILE, timeout=15.0)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute("SELECT * FROM anexos WHERE vestigio_id=? ORDER BY id ASC", (vid,))
            rows = [dict(r) for r in c.fetchall()]
            conn.close()
            self.responder_json({"anexos": rows})

        elif rota.startswith("/api/fav/pacote_preservado/"):
            vid = rota.split("/").pop()
            conn = sqlite3.connect(DB_FILE, timeout=15.0)
            conn.row_factory = sqlite3.Row
            c = conn.cursor()
            c.execute("SELECT * FROM vestigios WHERE id=?", (vid,))
            row_v = c.fetchone()
            if not row_v:
                conn.close()
                self.responder_json({"status": "erro", "mensagem": "FAV não encontrada"}, status=404)
                return
            v = dict(row_v)
            c.execute("SELECT * FROM movimentacoes WHERE vestigio_id=? ORDER BY data_hora ASC, id ASC", (vid,))
            movs = [dict(r) for r in c.fetchall()]
            c.execute("SELECT * FROM anexos WHERE vestigio_id=? ORDER BY id ASC", (vid,))
            anexos = [dict(r) for r in c.fetchall()]
            cfg_unidade, _, _ = ler_config_unidade(c)
            conn.close()

            buf = io.BytesIO()
            linhas_sha = []
            if v.get("hash_inicial"):
                nome_ini = (v.get("descricao_item") or "vestigio_inicial").replace(" ", "_")
                linhas_sha.append(f"{v['hash_inicial']}  {nome_ini}")

            anexos_meta_manifesto = []
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for idx_a, ax in enumerate(anexos, 1):
                    nome_orig = os.path.basename(ax.get("nome_arquivo") or f"anexo_{idx_a}")
                    nome_zip = f"anexos/{idx_a:02d}_{nome_orig}"
                    b64_data = ax.get("conteudo_base64") or ""
                    if "," in b64_data:
                        b64_data = b64_data.split(",", 1)[1]
                    try:
                        raw_ax = base64.b64decode(b64_data) if b64_data else b""
                    except Exception:
                        raw_ax = b""
                    if raw_ax:
                        zf.writestr(nome_zip, raw_ax)
                    h_ax = (ax.get("hash_sha256") or "").strip().lower()
                    if h_ax:
                        linhas_sha.append(f"{h_ax}  {nome_zip}")
                    anexos_meta_manifesto.append({
                        "id": ax.get("id"),
                        "arquivo": nome_zip,
                        "nome_original": nome_orig,
                        "origem_evidencia": ax.get("origem_evidencia", ""),
                        "data_upload": ax.get("data_upload", ""),
                        "hash_sha256": h_ax,
                        "metadados": ax.get("metadados_json", ""),
                    })

                manifesto = {
                    "sistema": "ESCRIBA - Controle de Custódia Digital (FAV) - PCRS",
                    "versao": obter_versao_local(),
                    "legislacao": "Lei n. 13.964/2019 (CPP, arts. 158-A a 158-F - 10 Etapas do Art. 158-B)",
                    "unidade": cfg_unidade,
                    "gerado_em_utc": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "vestigio": v,
                    "movimentacoes_hashchain": movs,
                    "anexos": anexos_meta_manifesto,
                }
                manifesto_bytes = json.dumps(manifesto, ensure_ascii=False, indent=2).encode("utf-8")
                selo_manifesto = hashlib.sha256(manifesto_bytes).hexdigest().lower()
                manifesto["selo_sha256_manifesto"] = selo_manifesto
                manifesto_final_bytes = json.dumps(manifesto, ensure_ascii=False, indent=2).encode("utf-8")
                zf.writestr("manifesto_selado.json", manifesto_final_bytes)
                linhas_sha.append(f"{hashlib.sha256(manifesto_final_bytes).hexdigest().lower()}  manifesto_selado.json")

                certidao = [
                    "==========================================================================",
                    "CERTIDAO DE COLETA E PRESERVACAO DE CADEIA DE CUSTODIA DIGITAL (FAV)",
                    f"POLICIA CIVIL DO RIO GRANDE DO SUL - {cfg_unidade['delegacia_nome']} ({cfg_unidade['dpri_nome']})",
                    "==========================================================================",
                    f"FAV N.: {v.get('num_fav', '')}",
                    f"BO: {v.get('ocorrencia', '-')} | IP: {v.get('inquerito', '-')} | Eproc: {v.get('processo', '-')}",
                    f"Vestigio: {v.get('tipo_vestigio', '-')} - {v.get('descricao_item', '-')}",
                    f"Origem Juridica: {v.get('origem_juridica', '-')}",
                    f"Tecnica de Coleta: {v.get('tecnica_coleta', '-')} | Dispositivo: {v.get('dispositivo_origem', '-')}",
                    f"Ferramenta Utilizada: {v.get('ferramenta_coleta', '-')}",
                    f"Policial Apreensor: {v.get('responsavel_inicial', '-')}",
                    f"Policial Analista: {v.get('analisado_por', '-')}",
                    f"Hash SHA-256 Inicial: {v.get('hash_inicial', '-')}",
                    "",
                    "FUNDAMENTACAO LEGAL:",
                    "Este registro observa integralmente a Lei n. 13.964/2019 (CPP, arts. 158-A a 158-F),",
                    "documentando as 10 etapas da cadeia de custodia do art. 158-B do CPP",
                    "(Reconhecimento, Isolamento, Fixacao, Coleta, Acondicionamento, Transporte,",
                    "Recebimento, Processamento, Armazenamento e Descarte) e garantindo a mesmidade",
                    "da prova digital mediante codigo Hash SHA-256 e encadeamento cronologico (Hashchain).",
                    "",
                    f"Selo SHA-256 do Manifesto JSON: {selo_manifesto}",
                    f"Gerado em (UTC): {manifesto['gerado_em_utc']}",
                    "==========================================================================",
                ]
                zf.writestr("CERTIDAO_DE_COLETA_FAV.txt", "\n".join(certidao).encode("utf-8"))
                zf.writestr("hashes.sha256", ("\n".join(linhas_sha) + "\n").encode("utf-8"))

            zip_bytes = buf.getvalue()
            num_limpo = str(v.get("num_fav") or vid).replace("/", "_")
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="FAV_{num_limpo}_pacote_preservado.zip"')
            self.send_header("Content-Length", str(len(zip_bytes)))
            self.end_headers()
            self.wfile.write(zip_bytes)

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

        conn = sqlite3.connect(DB_FILE, timeout=15.0)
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
                           proprietario=?, tipo_vestigio=?, tecnica_coleta=?, dispositivo_origem=?, origem_juridica=?, ferramenta_coleta=?, descricao_item=?, imei_serie=?, hash_inicial=?,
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
                            body.get("tecnica_coleta", ""),
                            body.get("dispositivo_origem", ""),
                            body.get("origem_juridica", ""),
                            body.get("ferramenta_coleta", ""),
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
                           (num_fav, ocorrencia, inquerito, processo, data_apreensao, proprietario, tipo_vestigio, tecnica_coleta, dispositivo_origem,
                            origem_juridica, ferramenta_coleta, descricao_item, imei_serie, hash_inicial, lacre_atual, status_atual, peticionado_eproc,
                            responsavel_inicial, analisado_por, data_envio_extracao, data_retorno_extracao, observacoes, justificativa_eproc)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (
                            fav_final,
                            body.get("ocorrencia", ""),
                            body.get("inquerito", ""),
                            body.get("processo", ""),
                            body.get("data_apreensao", ""),
                            body.get("proprietario", ""),
                            tipo_v,
                            body.get("tecnica_coleta", ""),
                            body.get("dispositivo_origem", ""),
                            body.get("origem_juridica", ""),
                            body.get("ferramenta_coleta", ""),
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
                etapa_cpp = str(body.get("etapa_cpp", "") or "").strip()
                quem_entregou = str(body.get("quem_entregou", "") or "").strip()
                quem_recebeu = str(body.get("quem_recebeu", "") or "").strip()
                matricula_func = str(body.get("matricula_funcional", "") or "").strip()
                estado_lacre = str(body.get("estado_lacre", "") or "").strip()
                condicao_disp = str(body.get("condicao_dispositivo", "") or "").strip()
                if body.get("id"):
                    ret_em = datetime.now().strftime("%d/%m/%Y %H:%M")
                    h_ant = obter_ultimo_hash_cadeia(c, body["vestigio_id"])
                    h_reg = calcular_hash_cadeia(
                        h_ant, body["vestigio_id"], body.get("data_hora", ""),
                        body.get("tipo_evento", ""), etapa_cpp, body.get("responsavel", ""),
                        body.get("justificativa", "") + f"|ret:{ret_em}"
                    )
                    c.execute(
                        '''UPDATE movimentacoes SET data_hora=?, tipo_evento=?, local_destino=?,
                           lacre_rompido=?, novo_lacre=?, justificativa=?, responsavel=?,
                           etapa_cpp=?, quem_entregou=?, quem_recebeu=?, matricula_funcional=?,
                           estado_lacre=?, condicao_dispositivo=?, hash_anterior=?, hash_registro=?, retificado_em=? WHERE id=?''',
                        (
                            body.get("data_hora", ""),
                            body.get("tipo_evento", ""),
                            body.get("local_destino", ""),
                            body.get("lacre_rompido", "-"),
                            body.get("novo_lacre", "-"),
                            body.get("justificativa", ""),
                            body.get("responsavel", ""),
                            etapa_cpp, quem_entregou, quem_recebeu, matricula_func,
                            estado_lacre, condicao_disp, h_ant, h_reg, ret_em,
                            body["id"],
                        ),
                    )
                else:
                    h_ant = obter_ultimo_hash_cadeia(c, body["vestigio_id"])
                    h_reg = calcular_hash_cadeia(
                        h_ant, body["vestigio_id"], body.get("data_hora", ""),
                        body.get("tipo_evento", ""), etapa_cpp, body.get("responsavel", ""),
                        body.get("justificativa", "")
                    )
                    c.execute(
                        '''INSERT INTO movimentacoes
                           (vestigio_id, data_hora, tipo_evento, local_destino, lacre_rompido, novo_lacre, justificativa, responsavel,
                            etapa_cpp, quem_entregou, quem_recebeu, matricula_funcional, estado_lacre, condicao_dispositivo, hash_anterior, hash_registro)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (
                            body["vestigio_id"],
                            body.get("data_hora", ""),
                            body.get("tipo_evento", ""),
                            body.get("local_destino", ""),
                            body.get("lacre_rompido", "-"),
                            body.get("novo_lacre", "-"),
                            body.get("justificativa", ""),
                            body.get("responsavel", ""),
                            etapa_cpp, quem_entregou, quem_recebeu, matricula_func,
                            estado_lacre, condicao_disp, h_ant, h_reg,
                        ),
                    )
                novo_lacre = (body.get("novo_lacre") or "").strip()
                if novo_lacre and novo_lacre != "-":
                    c.execute("UPDATE vestigios SET lacre_atual=? WHERE id=?", (novo_lacre, body["vestigio_id"]))
                proc_atualizado = str(body.get("processo_atualizado", "") or "").strip()
                if proc_atualizado:
                    c.execute("UPDATE vestigios SET processo=? WHERE id=?", (proc_atualizado, body["vestigio_id"]))
                ev_mov = (body.get("tipo_evento") or "").strip()
                if ev_mov in ("Concluído Peticionado eprocado", "Entregue no Fórum", "Descarte / Destinação Final (Art. 158-B, X)", "Concluído/Peticionado"):
                    c.execute("UPDATE vestigios SET status_atual=? WHERE id=?", (ev_mov, body["vestigio_id"]))
                elif ev_mov == "Análise de Dados Extraídos":
                    resp_m = (body.get("responsavel") or "").strip()
                    if resp_m:
                        c.execute("UPDATE vestigios SET status_atual=?, analisado_por=? WHERE id=?", ("Analisado", resp_m, body["vestigio_id"]))
                    else:
                        c.execute("UPDATE vestigios SET status_atual=? WHERE id=?", ("Analisado", body["vestigio_id"]))

            elif rota == "/api/anexo/hash":
                resposta_extra["hash_sha256"] = calcular_sha256_base64(body.get("conteudo_base64", ""))

            elif rota == "/api/captura/url":
                url_alvo = str(body.get("url", "") or "").strip()
                policial = str(body.get("policial_responsavel", "") or "").strip()
                if not url_alvo.startswith(("http://", "https://")):
                    raise ValueError("Informe uma URL válida iniciando com http:// ou https://")
                if not policial:
                    raise ValueError("Selecione o policial cadastrado responsável pela preservação da URL.")
                req_url = urllib.request.Request(
                    url_alvo,
                    headers={"User-Agent": "ESCRIBA-Custodia-PreservacaoWeb/15.3"},
                )
                with urllib.request.urlopen(req_url, timeout=15) as resp_url:
                    html_bytes = resp_url.read()
                    status_http = getattr(resp_url, "status", 200)
                    ctype = resp_url.headers.get("Content-Type", "text/html; charset=utf-8")
                hash_html = hashlib.sha256(html_bytes).hexdigest().lower()
                agora_loc = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
                agora_br = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
                agora_utc = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
                ts_arq = datetime.now().strftime("%Y%m%d_%H%M%S")
                nome_snap = f"pagina_preservada_{ts_arq}.html"
                b64_snap = "data:text/html;base64," + base64.b64encode(html_bytes).decode("ascii")
                meta_snap = json.dumps({
                    "url_origem": url_alvo,
                    "http_status": status_http,
                    "content_type": ctype,
                    "tamanho_bytes": len(html_bytes),
                    "capturado_em_local": agora_br,
                    "capturado_em_utc": agora_utc,
                }, ensure_ascii=False)
                c.execute(
                    '''INSERT INTO anexos
                       (vestigio_id, nome_arquivo, tipo_mime, conteudo_base64, data_upload, hash_sha256, origem_evidencia, metadados_json)
                       VALUES (?,?,?,?,?,?,?,?)''',
                    (
                        body["vestigio_id"],
                        nome_snap,
                        "text/html",
                        b64_snap,
                        agora_br[:16],
                        hash_html,
                        f"Preservação Web (URL) — {policial}",
                        meta_snap,
                    ),
                )
                just_url = (
                    f"Preservação integral de página web via servidor (/api/captura/url). "
                    f"URL: {url_alvo} | HTTP {status_http} | Arquivo: {nome_snap} ({round(len(html_bytes)/1024, 1)} KB) | "
                    f"Data/Hora Local: {agora_br} | UTC: {agora_utc} | Policial: {policial} | [SHA-256]: {hash_html}"
                )
                h_ant = obter_ultimo_hash_cadeia(c, body["vestigio_id"])
                h_reg = calcular_hash_cadeia(
                    h_ant, body["vestigio_id"], agora_loc[:16],
                    "Preservação Integral de Página Web (URL)", "III - Fixação", policial, just_url
                )
                c.execute(
                    '''INSERT INTO movimentacoes
                       (vestigio_id, data_hora, tipo_evento, local_destino, lacre_rompido, novo_lacre, justificativa, responsavel, etapa_cpp, hash_anterior, hash_registro)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                    (
                        body["vestigio_id"],
                        agora_loc[:16],
                        "Preservação Integral de Página Web (URL)",
                        url_alvo[:120],
                        "-",
                        "-",
                        just_url,
                        policial,
                        "III - Fixação",
                        h_ant,
                        h_reg,
                    ),
                )
                resposta_extra = {
                    "hash_sha256": hash_html,
                    "nome_arquivo": nome_snap,
                    "registrado_em_local": agora_br,
                    "registrado_em_utc": agora_utc,
                    "protocolo_rest": f"WEB-{body['vestigio_id']}-{int(time.time())}",
                }

            elif rota == "/api/captura/registrar":
                b64 = body.get("conteudo_base64", "") or ""
                hash_calc = calcular_sha256_base64(b64) if b64 else ""
                hash_final = hash_calc or str(body.get("hash_sha256", "")).strip().lower()
                policial = str(body.get("policial_responsavel", "")).strip()
                if not policial:
                    raise ValueError("Selecione o policial cadastrado responsável pela captura.")
                data_iso = str(body.get("data_hora_local", "") or datetime.now().strftime("%Y-%m-%dT%H:%M:%S")).strip()
                data_br = str(body.get("data_hora_br", "") or datetime.now().strftime("%d/%m/%Y %H:%M:%S")).strip()
                data_utc = str(body.get("data_hora_utc", "") or datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")).strip()
                nome_arq = str(body.get("nome_arquivo", "captura_tela")).strip()
                tipo_cap = str(body.get("tipo_captura", "Print de Tela (PNG)")).strip()
                tam_bytes = int(body.get("tamanho_bytes", 0) or 0)
                duracao_seg = body.get("duracao_segundos", "")
                anexo_salvo = False
                if b64:
                    c.execute(
                        '''INSERT INTO anexos
                           (vestigio_id, nome_arquivo, tipo_mime, conteudo_base64, data_upload, hash_sha256, origem_evidencia)
                           VALUES (?,?,?,?,?,?,?)''',
                        (
                            body["vestigio_id"],
                            nome_arq,
                            body.get("tipo_mime", "application/octet-stream"),
                            b64,
                            data_br[:16],
                            hash_final,
                            f"Captura em Tempo Real ({tipo_cap}) — {policial}",
                        ),
                    )
                    anexo_salvo = True
                tam_kb = round(tam_bytes / 1024, 1) if tam_bytes else 0
                dur_txt = f" | Duração: {duracao_seg}s" if duracao_seg not in ("", None, 0) else ""
                recorte_area = str(body.get("recorte_area", "") or "").strip()
                if recorte_area:
                    dur_txt += f" | {recorte_area}"
                just_rest = (
                    f"Captura de tela em tempo real registrada via REST (/api/captura/registrar). "
                    f"Arquivo: {nome_arq} ({tam_kb} KB{dur_txt}) | "
                    f"Data/Hora Local: {data_br} | UTC: {data_utc} | "
                    f"Policial: {policial} | [SHA-256]: {hash_final}"
                )
                c.execute(
                    '''INSERT INTO movimentacoes
                       (vestigio_id, data_hora, tipo_evento, local_destino, lacre_rompido, novo_lacre, justificativa, responsavel)
                       VALUES (?,?,?,?,?,?,?,?)''',
                    (
                        body["vestigio_id"],
                        data_iso[:16],
                        f"Captura de Tela em Tempo Real ({tipo_cap})",
                        "Estação de Trabalho Local (REST)",
                        "-",
                        "-",
                        just_rest,
                        policial,
                    ),
                )
                resposta_extra["hash_sha256"] = hash_final
                resposta_extra["anexo_salvo"] = anexo_salvo
                resposta_extra["policial_responsavel"] = policial
                resposta_extra["registrado_em_local"] = data_br
                resposta_extra["registrado_em_utc"] = data_utc
                resposta_extra["protocolo_rest"] = f"REST-{body['vestigio_id']}-{int(time.time())}"

            elif rota == "/api/anexo/salvar":
                hash_calc = calcular_sha256_base64(body.get("conteudo_base64", ""))
                hash_final = hash_calc or str(body.get("hash_sha256", "")).strip().lower()
                origem = str(body.get("origem_evidencia", "")).strip()
                meta_json = str(body.get("metadados_json", "") or "").strip()
                c.execute(
                    '''INSERT INTO anexos
                       (vestigio_id, nome_arquivo, tipo_mime, conteudo_base64, data_upload, hash_sha256, origem_evidencia, metadados_json)
                       VALUES (?,?,?,?,?,?,?,?)''',
                    (
                        body["vestigio_id"],
                        body["nome_arquivo"],
                        body.get("tipo_mime", "application/octet-stream"),
                        body["conteudo_base64"],
                        datetime.now().strftime("%Y-%m-%d %H:%M"),
                        hash_final,
                        origem,
                        meta_json,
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
                           (num_fav, ocorrencia, inquerito, processo, data_apreensao, proprietario, tipo_vestigio, tecnica_coleta, dispositivo_origem,
                            descricao_item, imei_serie, hash_inicial, lacre_atual, status_atual, peticionado_eproc,
                            analisado_por, data_envio_extracao, data_retorno_extracao, observacoes, justificativa_eproc)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                        (
                            v.get("num_fav", ""),
                            v.get("ocorrencia", ""),
                            v.get("inquerito", ""),
                            v.get("processo", ""),
                            v.get("data_apreensao", ""),
                            v.get("proprietario", ""),
                            v.get("tipo_vestigio", "Dispositivo Móvel (Celular / Tablet)"),
                            v.get("tecnica_coleta", ""),
                            v.get("dispositivo_origem", ""),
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

            elif rota == "/api/importar_db":
                conn.close()
                b64 = body.get("db_base64", "")
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                raw = base64.b64decode(b64)
                if not raw.startswith(b"SQLite format 3\x00"):
                    self.responder_json({"status": "erro", "mensagem": "O arquivo selecionado não é um banco SQLite (.db) válido."}, status=400)
                    return
                tmp_path = DB_FILE + f".tmp_{os.getpid()}"
                with open(tmp_path, "wb") as f:
                    f.write(raw)
                chk_conn = sqlite3.connect(tmp_path, timeout=10.0)
                chk_res = chk_conn.execute("PRAGMA quick_check").fetchone()
                chk_conn.close()
                if not chk_res or str(chk_res[0]).lower() != "ok":
                    try: os.remove(tmp_path)
                    except Exception: pass
                    self.responder_json({"status": "erro", "mensagem": "Banco SQLite corrompido ou inválido."}, status=400)
                    return
                if os.path.exists(DB_FILE):
                    bak_path = DB_FILE + f".bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                    try: shutil.copy2(DB_FILE, bak_path)
                    except Exception: pass
                shutil.copy2(tmp_path, DB_FILE)
                try: os.remove(tmp_path)
                except Exception: pass
                init_db()
                self.responder_json({"status": "ok", "destino": DB_FILE})
                return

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
