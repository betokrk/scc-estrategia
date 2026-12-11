#!/usr/bin/env python3
"""
SCC Estratégia — servidor.

Serve o app (HTML único) e guarda o que é escrito nele:

  · FCA de cada indicador (fato, causa, ação, prazo, responsável)
  · anexos desses FCAs (qualquer arquivo; imagem, PDF e planilha abrem na hora)

Tudo em arquivo, numa pasta só (FCA_PASTA), para sobreviver a reinício e deploy.
Sem banco: o volume do Railway dá o disco; o JSON guarda os registros e a pasta
`anexos/` guarda os arquivos.

Rotas
  GET  /                      app
  GET  /saude                 estado e contagem
  GET  /api/fca               todos os FCAs
  POST /api/fca               grava um FCA { cod, fato, causa, acao, prazo, resp }
  DELETE /api/fca/<cod>       apaga um FCA
  GET  /api/anexos/<cod>      lista os anexos de um FCA
  POST /api/anexos/<cod>      envia arquivo (multipart, campo `arquivo`)
  GET  /arquivo/<id>          abre/baixa o arquivo (inline para imagem/PDF)
  DELETE /arquivo/<id>        apaga
"""
import os
import io
import json
import time
import uuid
import shutil
import hashlib
import mimetypes
from datetime import datetime, timezone

from flask import Flask, request, jsonify, send_file, send_from_directory, abort, Response

RAIZ = os.path.dirname(os.path.abspath(__file__))
PASTA = os.environ.get('FCA_PASTA', os.path.join(RAIZ, 'dados'))
ANEXOS = os.path.join(PASTA, 'anexos')
DB = os.path.join(PASTA, 'fca.json')
LIMITE_MB = int(os.environ.get('FCA_LIMITE_MB', '25'))

os.makedirs(ANEXOS, exist_ok=True)

app = Flask(__name__, static_folder=None)
app.config['MAX_CONTENT_LENGTH'] = LIMITE_MB * 1024 * 1024


# ------------------------------------------------------------------ estado
def agora():
    return datetime.now(timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M')


def ler_db():
    try:
        with open(DB, encoding='utf-8') as f:
            d = json.load(f)
        if not isinstance(d, dict):
            return {}
        return d
    except Exception:
        return {}


def gravar_db(d):
    """Escreve em arquivo temporário e troca — se cair no meio, o antigo fica."""
    tmp = DB + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DB)


def seguro_nome(n):
    """Nome de arquivo sem caminho, sem caractere de controle."""
    n = os.path.basename(str(n or 'arquivo'))
    n = ''.join(c for c in n if c.isprintable() and c not in '\\/:*?"<>|')
    return n[:120] or 'arquivo'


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


# ------------------------------------------------------------------ app
@app.route('/')
def raiz():
    return send_from_directory(RAIZ, 'index.html')


@app.route('/<path:arq>')
def estatico(arq):
    """Arquivos do app (manifest, ícone). As rotas de API vêm antes."""
    alvo = os.path.join(RAIZ, arq)
    if os.path.isfile(alvo):
        return send_from_directory(RAIZ, arq)
    return send_from_directory(RAIZ, 'index.html')


@app.route('/saude')
def saude():
    d = ler_db()
    n_anexos = sum(len(v.get('anexos') or []) for v in d.values())
    tam = 0
    for v in d.values():
        for a in (v.get('anexos') or []):
            p = os.path.join(ANEXOS, a.get('arquivo', ''))
            if os.path.isfile(p):
                tam += os.path.getsize(p)
    disco = shutil.disk_usage(PASTA)
    return jsonify({
        'ok': True,
        'quando': agora(),
        'registros': len(d),
        'anexos': n_anexos,
        'anexos_mb': round(tam / 1048576, 2),
        'pasta': PASTA,
        'disco_livre_mb': round(disco.free / 1048576, 0),
        'dentro_do_volume': os.path.isdir(os.path.join(PASTA, 'anexos')),
        'limite_mb_por_arquivo': LIMITE_MB,
    })


# ------------------------------------------------------------------ FCA
@app.route('/api/fca', methods=['GET'])
def fca_lista():
    return jsonify(ler_db())


@app.route('/api/fca', methods=['POST'])
def fca_grava():
    corpo = request.get_json(silent=True) or {}
    cod = str(corpo.get('cod') or '').strip()
    if not cod:
        return jsonify({'erro': 'informe o codigo do indicador'}), 400
    d = ler_db()
    reg = d.get(cod) or {}
    for k in ('fato', 'causa', 'acao', 'prazo', 'resp'):
        if k in corpo:
            reg[k] = str(corpo.get(k) or '')
    reg['cod'] = cod
    reg['atualizado'] = agora()
    reg['autor'] = str(corpo.get('autor') or reg.get('autor') or '')
    reg.setdefault('anexos', [])
    d[cod] = reg
    gravar_db(d)
    return jsonify(reg)


@app.route('/api/fca/<cod>', methods=['DELETE'])
def fca_apaga(cod):
    d = ler_db()
    reg = d.pop(cod, None)
    if reg:
        for a in (reg.get('anexos') or []):
            p = os.path.join(ANEXOS, a.get('arquivo', ''))
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        gravar_db(d)
    return jsonify({'ok': True})


# ------------------------------------------------------------------ anexos
@app.route('/api/anexos/<cod>', methods=['GET'])
def anexos_lista(cod):
    d = ler_db()
    reg = d.get(cod) or {}
    return jsonify(reg.get('anexos') or [])


@app.route('/api/anexos/<cod>', methods=['POST'])
def anexos_envia(cod):
    arq = request.files.get('arquivo')
    if not arq or not arq.filename:
        return jsonify({'erro': 'nenhum arquivo recebido'}), 400
    nome = seguro_nome(arq.filename)
    dados = arq.read()
    if len(dados) > LIMITE_MB * 1024 * 1024:
        return jsonify({'erro': 'arquivo maior que %d MB' % LIMITE_MB}), 413
    if not dados:
        return jsonify({'erro': 'arquivo vazio'}), 400

    # o mesmo arquivo enviado duas vezes reaproveita o registro
    h = hashlib.sha1(dados).hexdigest()[:12]
    ext = os.path.splitext(nome)[1].lower()[:10]
    interno = '%s-%s%s' % (cod.replace('/', '_')[:40], h, ext)
    destino = os.path.join(ANEXOS, interno)
    if not os.path.isfile(destino):
        with open(destino, 'wb') as f:
            f.write(dados)

    d = ler_db()
    reg = d.get(cod) or {'cod': cod}
    lista = reg.get('anexos') or []
    igual = [a for a in lista if a.get('arquivo') == interno]
    if igual:
        return jsonify(igual[0])

    item = {
        'id': uuid.uuid4().hex[:12],
        'nome': nome,
        'arquivo': interno,
        'bytes': len(dados),
        'tipo': tipo_arquivo(nome, arq.mimetype),
        'mime': arq.mimetype or mimetypes.guess_type(nome)[0] or 'application/octet-stream',
        'quando': agora(),
    }
    lista.append(item)
    reg['anexos'] = lista
    reg['cod'] = cod
    reg.setdefault('atualizado', agora())
    d[cod] = reg
    gravar_db(d)
    return jsonify(item), 201


@app.route('/arquivo/<aid>')
def arquivo(aid):
    d = ler_db()
    for reg in d.values():
        for a in (reg.get('anexos') or []):
            if a.get('id') == aid:
                p = os.path.join(ANEXOS, a.get('arquivo', ''))
                if not os.path.isfile(p):
                    abort(404)
                inline = a.get('tipo') in ('imagem', 'pdf', 'video', 'audio', 'documento', 'planilha')
                return send_file(
                    p,
                    mimetype=a.get('mime'),
                    as_attachment=not inline,
                    download_name=a.get('nome'),
                    conditional=True,
                )
    abort(404)


@app.route('/arquivo/<aid>', methods=['DELETE'])
def arquivo_apaga(aid):
    d = ler_db()
    achou = False
    for cod, reg in list(d.items()):
        lista = reg.get('anexos') or []
        for a in list(lista):
            if a.get('id') == aid:
                p = os.path.join(ANEXOS, a.get('arquivo', ''))
                try:
                    if os.path.isfile(p):
                        os.remove(p)
                except Exception:
                    pass
                lista.remove(a)
                achou = True
        reg['anexos'] = lista
        d[cod] = reg
    if achou:
        gravar_db(d)
    return jsonify({'ok': achou})


@app.errorhandler(413)
def grande(e):
    return jsonify({'erro': 'arquivo maior que %d MB' % LIMITE_MB}), 413


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', '8000')))
