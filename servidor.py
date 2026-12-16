#!/usr/bin/env python3
"""
SCC Estratégia — servidor com login e permissão.

O HTML é o mesmo para todos. O servidor injeta nele só o que aquela pessoa
pode ver (empresas, indicadores, projetos) e confere de novo em CADA chamada.
Quem pedir o FCA de empresa que não é sua recebe 403, mesmo pela API.

Rotas
  GET  /entrar              tela de login
  POST /entrar              abre a sessão (cookie assinado)
  GET  /sair                encerra
  GET  /                    app com os dados do usuário logado
  GET  /saude               estado (sem dado sensível)
  GET  /api/quem            quem está logado
  GET  /api/fca             FCAs das empresas do usuário
  POST /api/fca             grava FCA (só de indicador permitido)
  DELETE /api/fca/<cod>     apaga FCA
  GET  /api/anexos/<cod>    lista anexos
  POST /api/anexos/<cod>    envia arquivo
  GET/DELETE /arquivo/<id>  abre / apaga arquivo
  GET  /api/usuarios        lista (admin vê todos; os outros só a si)
  POST /api/usuarios        grava permissões (admin)
  POST /api/senha           troca senha (admin, ou a própria)
"""
import os
import json
import time
import uuid
import hmac
import shutil
import base64
import hashlib
import mimetypes
from datetime import datetime, timezone

from flask import (Flask, request, jsonify, send_file, send_from_directory,
                   abort, Response, redirect, make_response, g)

RAIZ = os.path.dirname(os.path.abspath(__file__))
PASTA = os.environ.get('FCA_PASTA', os.path.join(RAIZ, 'dados'))
ANEXOS = os.path.join(PASTA, 'anexos')
DB_FCA = os.path.join(PASTA, 'fca.json')

MARCA_EXERCICIO = os.path.join(PASTA, 'exercicio.txt')


def semear_exercicio():
    """Primeira subida do exercício 2027.

    O volume é efêmero e o volume que existia guardava o cadastro de 2026
    (291 indicadores de 2026, 9 objetivos de 2026). O ambiente agora é o de
    2027, e o seed vem do repositório — uma vez só, marcado por arquivo,
    para não sobrescrever o que o cliente editar depois.
    """
    try:
        os.makedirs(PASTA, exist_ok=True)
        if os.path.isfile(MARCA_EXERCICIO):
            if open(MARCA_EXERCICIO, encoding='utf-8').read().strip() == '2027':
                return
        for nome in ('cadastros', 'mandala'):
            src = os.path.join(RAIZ, nome + '2027.json')
            if os.path.isfile(src):
                shutil.copyfile(src, os.path.join(PASTA, nome + '.json'))
        open(MARCA_EXERCICIO, 'w', encoding='utf-8').write('2027')
    except Exception as e:
        print('semear_exercicio:', e)


semear_exercicio()
DB_USU = os.path.join(PASTA, 'usuarios.json')
LIMITE_MB = int(os.environ.get('FCA_LIMITE_MB', '25'))
SESSAO_HORAS = int(os.environ.get('SCC_SESSAO_HORAS', '12'))
SEGREDO = os.environ.get('SCC_SEGREDO', '')

os.makedirs(ANEXOS, exist_ok=True)

app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = LIMITE_MB * 1024 * 1024


def agora():
    return datetime.now(timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M')


def ler_json(caminho, padrao):
    """Lê o arquivo. Se não existir ou estiver corrompido, devolve o padrão.
    Atenção: padrao=None significa 'arquivo pode não existir', não um tipo
    de dados — comparar com type(None) descartaria todo dict lido."""
    try:
        with open(caminho, encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        return padrao
    if padrao is None:
        return d
    return d if isinstance(d, type(padrao)) else padrao


def gravar_json(caminho, d):
    tmp = caminho + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


def segredo():
    global SEGREDO
    if SEGREDO:
        return SEGREDO
    p = os.path.join(PASTA, 'segredo.txt')
    if os.path.isfile(p):
        try:
            SEGREDO = open(p, encoding='utf-8').read().strip()
        except Exception:
            SEGREDO = ''
    if not SEGREDO:
        SEGREDO = base64.urlsafe_b64encode(os.urandom(32)).decode()
        try:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(SEGREDO)
        except Exception:
            pass
    return SEGREDO


def hash_senha(senha, sal=None):
    sal = sal or base64.urlsafe_b64encode(os.urandom(12)).decode()
    h = hashlib.pbkdf2_hmac('sha256', senha.encode(), sal.encode(), 120000)
    return sal, base64.b64encode(h).decode()


def confere_senha(senha, sal, alvo):
    if not sal or not alvo:
        return False
    h = hashlib.pbkdf2_hmac('sha256', senha.encode(), sal.encode(), 120000)
    return hmac.compare_digest(base64.b64encode(h).decode(), alvo)


# ---------------------------------------------------------------- base
EMPRESAS = ['DTL', 'RCL', 'RAL', 'RUL', 'RNL', 'RMS', 'RGL']
TELAS = ['mand', 'painel', 'mapa', 'indicadores', 'projetos', 'fca', 'reuniao', 'cad',
         'cfg', 'admin']

SEMENTE = [
    ('u1', 'roberto', 'Roberto Amaral', 'CEO', 'admin', EMPRESAS, TELAS),
    ('u2', 'renata', 'Renata', 'Diretoria', 'admin', EMPRESAS, TELAS),
    ('u3', 'lairto', 'Lairto', 'Diretor Ditec', 'gestor', ['DTL'], TELAS[:-1]),
    ('u4', 'celeste', 'Celeste Basquerote', 'Gerente Clube', 'gestor', ['RCL'], TELAS[:-1]),
    ('u5', 'marco', 'Marco', 'Controladoria', 'executor', ['DTL'], ['painel', 'mapa', 'indicadores']),
    ('u6', 'cleber', 'Jose Cleber', 'Coordenador Araucária', 'executor', ['RAL'], ['painel', 'mapa', 'indicadores']),
    ('u7', 'joacir', 'Joacir', 'Coordenador Urubici', 'executor', ['RUL'], ['painel', 'mapa', 'indicadores']),
]
SENHA_INICIAL = os.environ.get('SCC_SENHA_INICIAL', 'scc2026')


def usuarios():
    d = ler_json(DB_USU, {}) or {}
    # migração: 'cad' passou a existir depois; admin/gestor ganham, executor não
    mudou = False
    if isinstance(d, dict) and isinstance(d.get('usuarios'), list):
        for u in d['usuarios']:
            # 2027 tem planejamento da Holding (áreas de SCC). Sem a sigla SCC
            # na lista de empresas, os 31 indicadores das áreas sumiam da tela
            # e o painel mostrava 143 em vez de 174.
            if 'SCC' not in (u.get('emp') or []):
                u.setdefault('emp', []).append('SCC')
                mudou = True
            if 'mand' not in (u.get('mod') or []):
                u.setdefault('mod', []).insert(0, 'mand')
                mudou = True
            quer = u.get('nivel') in ('admin', 'gestor')
            tem = 'cad' in (u.get('mod') or [])
            if quer and not tem:
                u.setdefault('mod', []).append('cad')
                mudou = True
            elif not quer and tem:
                u['mod'] = [m for m in u['mod'] if m != 'cad']
                mudou = True
            # Configurações: tela de quem administra; o executor não vê
            temc = 'cfg' in (u.get('mod') or [])
            if quer and not temc:
                u.setdefault('mod', []).append('cfg')
                mudou = True
            elif not quer and temc:
                u['mod'] = [m for m in u['mod'] if m != 'cfg']
                mudou = True
        if mudou:
            gravar_json(DB_USU, d)
    if not isinstance(d, dict) or 'usuarios' not in d:
        lista = []
        for uid, login, nome, cargo, nivel, emp, mod in SEMENTE:
            sal, h = hash_senha(SENHA_INICIAL)
            lista.append({'id': uid, 'login': login, 'nome': nome, 'cargo': cargo,
                          'nivel': nivel, 'emp': list(emp), 'mod': list(mod),
                          'sal': sal, 'senha': h})
        d = {'usuarios': lista}
        gravar_json(DB_USU, d)
    return d


def achar_usuario(login):
    alvo = str(login or '').strip().lower()
    for u in usuarios()['usuarios']:
        if str(u.get('login', '')).lower() == alvo:
            return u
    return None


# ---------------------------------------------------------------- sessão
def assinar(conteudo):
    mac = hmac.new(segredo().encode(), conteudo.encode(), hashlib.sha256).hexdigest()[:32]
    return '%s.%s' % (base64.urlsafe_b64encode(conteudo.encode()).decode(), mac)


def abrir_cookie(valor):
    try:
        corpo, mac = valor.split('.', 1)
        conteudo = base64.urlsafe_b64decode(corpo.encode()).decode()
        esperado = hmac.new(segredo().encode(), conteudo.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(mac, esperado):
            return None
        dado = json.loads(conteudo)
        return dado if dado.get('exp', 0) > time.time() else None
    except Exception:
        return None


def usuario_do_pedido():
    if 'usuario' in g:
        return g.usuario
    g.usuario = None
    dado = None
    bruto = request.cookies.get('sccses')
    if bruto:
        dado = abrir_cookie(bruto)
    if not dado:
        tok = request.headers.get('X-Scc-Token') or request.args.get('token')
        if tok:
            dado = abrir_cookie(tok)
    if not dado:
        return None
    for u in usuarios()['usuarios']:
        if u['id'] == dado.get('u'):
            g.usuario = u
            break
    return g.usuario


def exigir():
    u = usuario_do_pedido()
    if not u:
        return None, (jsonify({'erro': 'sessão expirada, entre de novo'}), 401)
    return u, None


# ---------------------------------------------------------------- dados
DADOS = {}


def carregar_dados():
    global DADOS
    d = ler_json(os.path.join(RAIZ, 'dados.json'), {})
    d['_div_de_cod'] = {str(i.get('cod')): i.get('div') for i in d.get('inds', [])}
    DADOS = d
    return d


def cods_visiveis(u):
    mapa = (DADOS or carregar_dados()).get('_div_de_cod') or {}
    permitidas = set(u.get('emp') or [])
    return {c for c, d in mapa.items() if d in permitidas}


def dados_do_usuario(u):
    d = DADOS or carregar_dados()
    permitidas = set(u.get('emp') or [])
    return {
        'empresas': [e for e in d.get('empresas', []) if e.get('id') in permitidas],
        'inds': [i for i in d.get('inds', []) if i.get('div') in permitidas],
        'projs': [p for p in d.get('projs', []) if p.get('div') in permitidas],
        'objs2026': d.get('objs2026', []),
        'objs2027': d.get('objs2027', []),
    }


# ---------------------------------------------------------------- login
HTML_LOGIN = """<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Entrar · SCC Estratégia</title>
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#070C0D;
 color:#E6EEF0;font-family:Inter,system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;padding:22px}
.caixa{width:100%;max-width:372px}
body.com-fundo .caixa{padding:26px 24px 20px;border-radius:14px;
 background:rgba(8,14,16,.72);border:1px solid rgba(255,255,255,.10);
 box-shadow:0 18px 60px rgba(0,0,0,.55);backdrop-filter:blur(9px) saturate(115%);
 -webkit-backdrop-filter:blur(9px) saturate(115%)}
body.com-fundo input{background:rgba(4,9,10,.82);border-color:rgba(255,255,255,.20)}
body.com-fundo input:focus{border-color:#41E287;box-shadow:0 0 0 3px rgba(55,214,122,.22)}
@media(max-width:520px){body.com-fundo .caixa{padding:22px 18px 16px}
 body.com-fundo{background-attachment:scroll}}
.marca{display:flex;align-items:center;gap:11px;margin-bottom:26px}
.selo{width:34px;height:34px;border-radius:9px;background:#37D67A;display:grid;place-items:center;
 font-weight:900;color:#05130B;font-size:17px}
.marca b{display:block;font-size:14px}
.marca span{display:block;font-size:10.5px;color:#7E9197;letter-spacing:.11em;text-transform:uppercase;margin-top:2px}
h1{font-size:19px;margin:0 0 5px}
p.sub{margin:0 0 20px;font-size:12px;color:#8CA0A6;line-height:1.5}
label{display:block;font-size:10px;letter-spacing:.11em;text-transform:uppercase;color:#7E9197;
 font-weight:700;margin:0 0 6px}
input{width:100%;padding:11px 12px;border-radius:8px;border:1px solid #223033;background:#0D1416;
 color:#E6EEF0;font-size:14px;font-family:inherit;outline:none}
input:focus{border-color:#37D67A;box-shadow:0 0 0 3px rgba(55,214,122,.12)}
.campo{margin-bottom:13px}
button{width:100%;padding:11px;border:0;border-radius:8px;background:#37D67A;color:#05130B;
 font-weight:800;font-size:13.5px;font-family:inherit;cursor:pointer;margin-top:4px}
button:hover{background:#41E287}
.erro{background:rgba(255,107,107,.12);border:1px solid rgba(255,107,107,.34);color:#FFB3B3;
 font-size:12px;padding:9px 11px;border-radius:7px;margin-bottom:13px;line-height:1.45}
.pe{margin-top:20px;font-size:10.5px;color:#5E7076;line-height:1.6;text-align:center}
/* Personalização do Login (16/12): com imagem anexada, o fundo cobre a tela
   inteira em qualquer tamanho. O cartão de entrada ganha um véu próprio para
   os campos continuarem legíveis sobre qualquer foto. */
{CSS_FUNDO}
</style></head><body class="{CLASSE_FUNDO}">
<form class="caixa" method="post" action="/entrar">
  <div class="marca"><div class="selo">S</div>
    <div><b>SCC Estratégia</b><span>Grupo SCC</span></div></div>
  <h1>Entrar</h1>
  <p class="sub">Use o acesso que a diretoria liberou para você.</p>
  {ERRO}
  <div class="campo"><label for="u">Usuário</label>
    <input id="u" name="login" autocomplete="username" required autofocus value="{LOGIN}"></div>
  <div class="campo"><label for="s">Senha</label>
    <input id="s" name="senha" type="password" autocomplete="current-password" required></div>
  <button type="submit">Entrar</button>
  <div class="pe">Cada pessoa vê só as empresas e as telas liberadas para ela.</div>
</form></body></html>"""


@app.route('/entrar', methods=['GET', 'POST'])
def entrar():
    erro = ''
    login = ''
    if request.method == 'POST':
        login = (request.form.get('login') or '').strip()
        senha = request.form.get('senha') or ''
        u = achar_usuario(login)
        if not u or not confere_senha(senha, u.get('sal'), u.get('senha')):
            time.sleep(0.35)
            erro = '<div class="erro">Usuário ou senha não conferem.</div>'
        else:
            dado = {'u': u['id'], 'exp': time.time() + SESSAO_HORAS * 3600}
            resp = make_response(redirect('/'))
            resp.set_cookie('sccses', assinar(json.dumps(dado)), httponly=True,
                            samesite='Lax', max_age=SESSAO_HORAS * 3600,
                            secure=request.is_secure)
            return resp
    # o fundo personalizado vem do que está anexado agora; sem imagem, css
    # vazio e classe vazia — a tela fica exatamente como era antes
    try:
        css_fundo, _url = LGP['css_do_fundo']()
    except Exception:
        css_fundo = ''
    html = (HTML_LOGIN
            .replace('{CSS_FUNDO}', css_fundo)
            .replace('{CLASSE_FUNDO}', 'com-fundo' if css_fundo else '')
            .replace('{ERRO}', erro)
            .replace('{LOGIN}', login.replace('"', '')))
    return Response(html, mimetype='text/html',
                    headers={'Cache-Control': 'no-store'})


@app.route('/sair')
def sair():
    resp = make_response(redirect('/entrar'))
    resp.set_cookie('sccses', '', expires=0)
    return resp


# ---------------------------------------------------------------- app
def montar_html(u):
    base = open(os.path.join(RAIZ, 'index.html'), encoding='utf-8').read()
    d = dados_do_usuario(u)

    # DB: só o que a pessoa pode ver
    i = base.find('var DB = ')
    if i > 0:
        j = base.find('\n', i)
        base = base[:i] + 'var DB = ' + json.dumps(d, ensure_ascii=False) + ';' + base[j:]

    # CFG.usuarios: admin vê todos; os outros se veem só a si
    todos = usuarios()['usuarios']
    if u.get('nivel') == 'admin':
        pub = [{k: x.get(k) for k in ('id', 'nome', 'cargo', 'nivel', 'emp', 'mod')} for x in todos]
    else:
        pub = [{k: u.get(k) for k in ('id', 'nome', 'cargo', 'nivel', 'emp', 'mod')}]
    k = base.find('var CFG={')
    if k > 0:
        a = base.find('usuarios:[', k)
        # fecha no colchete que realmente encerra a lista de usuários
        prof = 0
        b = -1
        for pos in range(base.find('[', a), len(base)):
            c = base[pos]
            if c == '[':
                prof += 1
            elif c == ']':
                prof -= 1
                if prof == 0:
                    b = pos
                    break
        if a > 0 and b > a:
            base = (base[:a] + 'usuarios:' + json.dumps(pub, ensure_ascii=False)
                    + base[b + 1:])

    # começa no usuário da sessão, sem escolha local
    base = base.replace(
        "var SES={usuario:CFG.usuarios[0],empresa:'todas',mes:9};",
        "var SES={usuario:CFG.usuarios[0],empresa:'todas',mes:9};"
        "window.SCC_SESSAO=" + json.dumps(
            {'nome': u['nome'], 'cargo': u.get('cargo', ''), 'nivel': u.get('nivel', ''),
             'login': u.get('login', '')}, ensure_ascii=False) + ";", 1)
    return base


@app.route('/')
def raiz():
    u = usuario_do_pedido()
    if not u:
        return redirect('/entrar')
    return Response(montar_html(u), mimetype='text/html',
                    headers={'Cache-Control': 'no-store'})


@app.route('/<path:arq>')
def estatico(arq):
    alvo = os.path.join(RAIZ, arq)
    if os.path.isfile(alvo):
        return send_from_directory(RAIZ, arq)
    u = usuario_do_pedido()
    if not u:
        return redirect('/entrar')
    return Response(montar_html(u), mimetype='text/html')


@app.route('/saude')
def saude():
    d = ler_json(DB_FCA, {})
    n = sum(len(v.get('anexos') or []) for v in d.values())
    disco = shutil.disk_usage(PASTA)
    return jsonify({
        'ok': True, 'quando': agora(), 'registros': len(d), 'anexos': n,
        'usuarios': len(usuarios()['usuarios']),
        'indicadores': len((DADOS or carregar_dados()).get('inds', [])),
        'planos': len((ler_json(os.path.join(PASTA, 'planos.json'), {}) or {}).get('itens', [])),
        'reunioes': len((ler_json(os.path.join(PASTA, 'reunioes.json'), {}) or {}).get('reunioes', [])),
        'acoes_reuniao': len((ler_json(os.path.join(PASTA, 'reunioes.json'), {}) or {}).get('acoes', [])),
        'disco_livre_mb': round(disco.free / 1048576),
        'protegido': True, 'login': True,
    })


@app.route('/api/quem')
def quem():
    u = usuario_do_pedido()
    if not u:
        return jsonify({'logado': False}), 401
    return jsonify({'logado': True, 'nome': u['nome'], 'cargo': u.get('cargo'),
                    'nivel': u.get('nivel'), 'emp': u.get('emp'), 'mod': u.get('mod')})


# ---------------------------------------------------------------- FCA
# Um indicador pode ter MAIS DE UM FCA (um por causa raiz encontrada).
# Guardamos {cod: {itens: [ {id, fato, causa, acao, prazo, resp, status, ...} ]}}
# e continuamos lendo o formato antigo {cod: {fato, causa, ...}} como um item só.
def _fca_normaliza(reg):
    """Garante a lista de itens, migrando o registro antigo de item único."""
    if not isinstance(reg, dict):
        reg = {}
    itens = reg.get('itens')
    if not isinstance(itens, list):
        itens = []
        if reg.get('fato') or reg.get('causa') or reg.get('acao'):
            itens.append({
                'id': 'f1', 'fato': reg.get('fato', ''), 'causa': reg.get('causa', ''),
                'acao': reg.get('acao', ''), 'prazo': reg.get('prazo', ''),
                'resp': reg.get('resp', ''), 'status': reg.get('status') or 'aberto',
                'criado': reg.get('atualizado') or '', 'autor': reg.get('autor') or '',
                'anexos': reg.get('anexos') or [],
            })
    reg['itens'] = itens
    return reg


@app.route('/api/fca', methods=['GET'])
def fca_lista():
    u, err = exigir()
    if err:
        return err
    d = ler_json(DB_FCA, {})
    vis = cods_visiveis(u)
    saida = {}
    for k, v in d.items():
        if k in vis:
            saida[k] = _fca_normaliza(v)
    return jsonify(saida)


@app.route('/api/fca', methods=['POST'])
def fca_grava():
    u, err = exigir()
    if err:
        return err
    corpo = request.get_json(silent=True) or {}
    cod = str(corpo.get('cod') or '').strip()
    if not cod:
        return jsonify({'erro': 'informe o código do indicador'}), 400
    if cod not in cods_visiveis(u):
        return jsonify({'erro': 'este indicador não é da sua empresa'}), 403
    d = ler_json(DB_FCA, {})
    reg = _fca_normaliza(d.get(cod) or {})
    iid = str(corpo.get('id') or '').strip()

    if iid:
        # editar um FCA existente
        alvo = [x for x in reg['itens'] if str(x.get('id')) == iid]
        if not alvo:
            return jsonify({'erro': 'FCA não encontrado'}), 404
        it = alvo[0]
        for k in ('fato', 'causa', 'acao', 'prazo', 'resp', 'status'):
            if k in corpo:
                it[k] = str(corpo.get(k) or '')
        it['atualizado'] = agora()
        it['autor'] = u.get('nome')
    else:
        # novo FCA para o mesmo indicador
        it = {'id': 'f' + uuid.uuid4().hex[:6]}
        for k in ('fato', 'causa', 'acao', 'prazo', 'resp', 'status'):
            it[k] = str(corpo.get(k) or '')
        it['status'] = it.get('status') or 'aberto'
        it['anexos'] = []
        it['criado'] = agora()
        it['autor'] = u.get('nome')
        reg['itens'].append(it)

    reg['cod'] = cod
    reg['atualizado'] = agora()
    reg['autor'] = u.get('nome')
    d[cod] = reg
    gravar_json(DB_FCA, d)
    return jsonify({'cod': cod, 'itens': reg['itens']}), 201


@app.route('/api/fca/<cod>/<fid>', methods=['DELETE'])
def fca_apaga_item(cod, fid):
    u, err = exigir()
    if err:
        return err
    if cod not in cods_visiveis(u):
        return jsonify({'erro': 'este indicador não é da sua empresa'}), 403
    d = ler_json(DB_FCA, {})
    reg = _fca_normaliza(d.get(cod) or {})
    reg['itens'] = [x for x in reg['itens'] if str(x.get('id')) != fid]
    if reg['itens']:
        d[cod] = reg
    else:
        d.pop(cod, None)
    gravar_json(DB_FCA, d)
    return jsonify({'ok': True})


@app.route('/api/fca/<cod>', methods=['DELETE'])
def fca_apaga(cod):
    """Apaga TODOS os FCAs do indicador."""
    u, err = exigir()
    if err:
        return err
    if cod not in cods_visiveis(u):
        return jsonify({'erro': 'este indicador não é da sua empresa'}), 403
    d = ler_json(DB_FCA, {})
    reg = d.pop(cod, None)
    if reg:
        for it in _fca_normaliza(reg).get('itens') or []:
            for a in (it.get('anexos') or []):
                try:
                    p = os.path.join(ANEXOS, a.get('arquivo', ''))
                    if os.path.isfile(p):
                        os.remove(p)
                except Exception:
                    pass
        gravar_json(DB_FCA, d)
    return jsonify({'ok': True})


# ---------------------------------------------------------------- anexos
def acha_anexo(aid):
    d = ler_json(DB_FCA, {})
    for cod, reg in d.items():
        for a in (reg.get('anexos') or []):
            if a.get('id') == aid:
                return cod, reg, a
    return None, None, None


@app.route('/api/anexos/<cod>', methods=['GET'])
def anexos_lista(cod):
    u, err = exigir()
    if err:
        return err
    if cod not in cods_visiveis(u):
        return jsonify({'erro': 'este indicador não é da sua empresa'}), 403
    d = ler_json(DB_FCA, {})
    return jsonify((d.get(cod) or {}).get('anexos') or [])


def tipo_arquivo(nome, mime=None):
    mime = mime or mimetypes.guess_type(nome)[0] or 'application/octet-stream'
    if mime.startswith('image/'):
        return 'imagem'
    if mime == 'application/pdf' or nome.lower().endswith('.pdf'):
        return 'pdf'
    if mime.startswith('video/'):
        return 'video'
    if mime.startswith('audio/'):
        return 'audio'
    if nome.lower().endswith(('.xlsx', '.xls', '.csv', '.ods')):
        return 'planilha'
    if nome.lower().endswith(('.docx', '.doc', '.odt', '.txt', '.md')):
        return 'documento'
    return 'outro'


def seguro_nome(n):
    n = os.path.basename(str(n or 'arquivo'))
    n = ''.join(c for c in n if c.isprintable() and c not in '\\/:*?"<>|')
    return n[:120] or 'arquivo'


@app.route('/api/anexos/<cod>', methods=['POST'])
def anexos_envia(cod):
    u, err = exigir()
    if err:
        return err
    if cod not in cods_visiveis(u):
        return jsonify({'erro': 'este indicador não é da sua empresa'}), 403
    arq = request.files.get('arquivo')
    if not arq or not arq.filename:
        return jsonify({'erro': 'nenhum arquivo recebido'}), 400
    nome = seguro_nome(arq.filename)
    dados = arq.read()
    if len(dados) > LIMITE_MB * 1024 * 1024:
        return jsonify({'erro': 'arquivo maior que %d MB' % LIMITE_MB}), 413
    if not dados:
        return jsonify({'erro': 'arquivo vazio'}), 400

    h = hashlib.sha1(dados).hexdigest()[:12]
    ext = os.path.splitext(nome)[1].lower()[:10]
    interno = '%s-%s%s' % (cod.replace('/', '_')[:40], h, ext)
    destino = os.path.join(ANEXOS, interno)
    if not os.path.isfile(destino):
        with open(destino, 'wb') as f:
            f.write(dados)

    d = ler_json(DB_FCA, {})
    reg = d.get(cod) or {'cod': cod}
    lista = reg.get('anexos') or []
    for a in lista:
        if a.get('arquivo') == interno:
            return jsonify(a)
    item = {
        'id': uuid.uuid4().hex[:12], 'nome': nome, 'arquivo': interno,
        'bytes': len(dados), 'tipo': tipo_arquivo(nome, arq.mimetype),
        'mime': arq.mimetype or mimetypes.guess_type(nome)[0] or 'application/octet-stream',
        'quando': agora(), 'por': u['nome'],
    }
    lista.append(item)
    reg['anexos'] = lista
    reg['cod'] = cod
    reg.setdefault('atualizado', agora())
    d[cod] = reg
    gravar_json(DB_FCA, d)
    return jsonify(item), 201


@app.route('/arquivo-plano/<iid>/<aid>')
def arquivo_plano(iid, aid):
    """Baixa o anexo de um plano. Confere a unidade do plano no servidor:
    o arquivo não é público nem adivinhável."""
    u, err = exigir()
    if err:
        return err
    d = ler_json(os.path.join(PASTA, 'planos.json'), {}) or {}
    a = next((i for i in (d.get('itens') or []) if i.get('id') == iid), None)
    if not a:
        abort(404)
    if u.get('nivel') != 'admin' and a.get('unidade') not in (u.get('emp') or []):
        abort(403)
    item = next((x for x in (a.get('anexos') or []) if x.get('id') == aid), None)
    if not item:
        abort(404)
    p = os.path.join(PASTA, 'anexos', item.get('arquivo', ''))
    if not os.path.isfile(p):
        abort(404)
    return send_file(p, mimetype=item.get('mime'), as_attachment=False,
                     download_name=item.get('nome'), conditional=True)


@app.route('/arquivo/<aid>')
def arquivo(aid):
    u, err = exigir()
    if err:
        return err
    cod, reg, a = acha_anexo(aid)
    if not a:
        abort(404)
    if cod not in cods_visiveis(u):
        abort(403)
    p = os.path.join(ANEXOS, a.get('arquivo', ''))
    if not os.path.isfile(p):
        abort(404)
    inline = a.get('tipo') in ('imagem', 'pdf', 'video', 'audio', 'documento', 'planilha')
    return send_file(p, mimetype=a.get('mime'), as_attachment=not inline,
                     download_name=a.get('nome'), conditional=True)


@app.route('/arquivo/<aid>', methods=['DELETE'])
def arquivo_apaga(aid):
    u, err = exigir()
    if err:
        return err
    cod, reg, a = acha_anexo(aid)
    if not a:
        return jsonify({'ok': False})
    if cod not in cods_visiveis(u):
        return jsonify({'erro': 'este indicador não é da sua empresa'}), 403
    d = ler_json(DB_FCA, {})
    reg = d.get(cod) or {}
    reg['anexos'] = [x for x in (reg.get('anexos') or []) if x.get('id') != aid]
    d[cod] = reg
    gravar_json(DB_FCA, d)
    try:
        p = os.path.join(ANEXOS, a.get('arquivo', ''))
        if os.path.isfile(p):
            os.remove(p)
    except Exception:
        pass
    return jsonify({'ok': True})


# ---------------------------------------------------------------- usuários
CAMPOS_PUB = ('id', 'login', 'nome', 'cargo', 'nivel', 'emp', 'mod')


@app.route('/api/usuarios', methods=['GET'])
def usu_lista():
    u, err = exigir()
    if err:
        return err
    todos = usuarios()['usuarios']
    if u.get('nivel') != 'admin':
        todos = [x for x in todos if x['id'] == u['id']]
    return jsonify([{k: x.get(k) for k in CAMPOS_PUB} for x in todos])


@app.route('/api/usuarios', methods=['POST'])
def usu_grava():
    u, err = exigir()
    if err:
        return err
    if u.get('nivel') != 'admin':
        return jsonify({'erro': 'só a diretoria altera permissões'}), 403
    corpo = request.get_json(silent=True) or {}
    uid = str(corpo.get('id') or '')
    d = usuarios()
    alvo = [x for x in d['usuarios'] if x['id'] == uid]
    if not alvo:
        return jsonify({'erro': 'usuário não encontrado'}), 404
    a = alvo[0]
    if 'emp' in corpo:
        a['emp'] = [e for e in (corpo.get('emp') or []) if e in EMPRESAS] or ['DTL']
    if 'mod' in corpo:
        a['mod'] = [m for m in (corpo.get('mod') or []) if m in TELAS] or ['painel']
    if corpo.get('nivel') in ('admin', 'gestor', 'executor'):
        a['nivel'] = corpo['nivel']
    if corpo.get('cargo'):
        a['cargo'] = str(corpo['cargo'])[:60]
    gravar_json(DB_USU, d)
    return jsonify({k: a.get(k) for k in CAMPOS_PUB})


@app.route('/api/senha', methods=['POST'])
def senha():
    u, err = exigir()
    if err:
        return err
    corpo = request.get_json(silent=True) or {}
    alvo_id = str(corpo.get('id') or u['id'])
    nova = str(corpo.get('senha') or '')
    if len(nova) < 6:
        return jsonify({'erro': 'a senha precisa de 6 caracteres'}), 400
    if alvo_id != u['id'] and u.get('nivel') != 'admin':
        return jsonify({'erro': 'só a diretoria troca a senha de outra pessoa'}), 403
    d = usuarios()
    alvo = [x for x in d['usuarios'] if x['id'] == alvo_id]
    if not alvo:
        return jsonify({'erro': 'usuário não encontrado'}), 404
    alvo[0]['sal'], alvo[0]['senha'] = hash_senha(nova)
    alvo[0]['senha_trocada'] = agora()
    gravar_json(DB_USU, d)
    return jsonify({'ok': True})


@app.errorhandler(413)
def grande(e):
    return jsonify({'erro': 'arquivo maior que %d MB' % LIMITE_MB}), 413


# ---------------------------------------------------------------- cadastros
# Módulo separado: indicadores, objetivos, pilares, empresas, unidades,
# categorias, pessoas. Cada escrita é conferida por permissão no servidor.
import cadastros as _cad
CAD = _cad.ligar(app, {
    'ler_json': ler_json, 'gravar_json': gravar_json, 'agora': agora,
    'exigir': exigir, 'usuario_do_pedido': usuario_do_pedido,
    'PASTA': PASTA, 'RAIZ': RAIZ, 'EMPRESAS': EMPRESAS, 'TELAS': TELAS,
    'carregar_dados': carregar_dados,
})

# Reunião mensal: calendário, atas digitais e ações/encaminhamentos.
import reuniao as _reu
REU = _reu.ligar(app, {
    'ler_json': ler_json, 'gravar_json': gravar_json, 'agora': agora,
    'exigir': exigir, 'PASTA': PASTA, 'RAIZ': RAIZ,
})

# Planos de Ação: a árvore pilar › FCS › objetivo › projeto › subação, com
# status, previsão, comentários, anexos, vínculo com indicador e receita/despesa.
import planos as _pl
PL = _pl.ligar(app, {
    'ler_json': ler_json, 'gravar_json': gravar_json, 'agora': agora,
    'exigir': exigir, 'PASTA': PASTA, 'RAIZ': RAIZ,
})

# Mandalas oficiais: o cliente anexa a imagem em Configurações e a tela mostra
# exatamente esse arquivo — nada é redesenhado.
import mandalas_oficiais as _mof
MOF = _mof.ligar(app, {
    'ler_json': ler_json, 'gravar_json': gravar_json, 'agora': agora,
    'exigir': exigir, 'PASTA': PASTA, 'RAIZ': RAIZ,
})

# Personalização do Login: a imagem de fundo anexada em Configurações.
# O /entrar consulta este módulo para injetar o fundo; sem imagem, nada muda.
import login_personalizacao as _lgp
LGP = _lgp.ligar(app, {
    'ler_json': ler_json, 'gravar_json': gravar_json, 'agora': agora,
    'exigir': exigir, 'PASTA': PASTA, 'RAIZ': RAIZ,
})

# Mandala Estratégica 2027: o início do planejamento.
import mandala as _man
MAN = _man.ligar(app, {
    'ler_json': ler_json, 'gravar_json': gravar_json, 'agora': agora,
    'exigir': exigir, 'PASTA': PASTA, 'RAIZ': RAIZ,
})


carregar_dados()
usuarios()
try:
    CAD['semear']()
except Exception as _e:
    print('aviso: semente de cadastros não rodou:', _e)
try:
    MAN['carregar']()
except Exception as _e:
    print('aviso: semente da mandala não rodou:', _e)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', '8000')))
