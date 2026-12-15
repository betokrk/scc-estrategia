#!/usr/bin/env python3
"""
Mandalas oficiais — três imagens anexadas em Configurações › Mandalas Estratégicas.

O sistema NÃO desenha a mandala: ele mostra o arquivo que o cliente anexou.
Cada slot tem no máximo uma imagem (a vigente); anexar outra substitui.

  GET    /api/mandalas-oficiais              quais slots e o que está anexado
  POST   /api/mandalas-oficiais/<slot>       envia/atualiza a imagem
  DELETE /api/mandalas-oficiais/<slot>       remove a imagem do slot
  GET    /mandala-oficial/<slot>?v=<ts>      serve a imagem (inline)
"""
import os
import uuid
import hashlib
import mimetypes

from flask import request, jsonify, send_file, abort, make_response

SLOTS = [
    ('scc', 'SCC Serra'),
    ('ditec', 'DITEC'),
    ('radios', 'Rádios'),
]
SLOT_IDS = [s[0] for s in SLOTS]
LIMITE_MB = 25
EXT_OK = ('.png', '.jpg', '.jpeg', '.webp', '.gif', '.svg', '.pdf')


def ligar(app, ctx):
    RAIZ = ctx['RAIZ']
    PASTA = ctx['PASTA']
    exigir = ctx['exigir']
    ler_json = ctx['ler_json']
    gravar_json = ctx['gravar_json']
    agora = ctx['agora']

    pasta = os.path.join(PASTA, 'mandalas')
    os.makedirs(pasta, exist_ok=True)
    DB = os.path.join(PASTA, 'mandalas-oficiais.json')

    def registro():
        d = ler_json(DB, {})
        if not isinstance(d, dict):
            d = {}
        d.setdefault('slots', {})
        return d

    def pode_editar(u):
        """Só admin troca a imagem oficial — é a identidade visual do grupo."""
        return (u or {}).get('nivel') == 'admin'

    def item(slot):
        d = registro()
        return (d.get('slots') or {}).get(slot)

    @app.route('/api/mandalas-oficiais', methods=['GET'])
    def mandalas_oficiais():
        u, err = exigir()
        if err:
            return err
        d = registro()
        out = []
        for sid, nome in SLOTS:
            it = (d.get('slots') or {}).get(sid)
            out.append({
                'slot': sid, 'nome': nome,
                'tem': bool(it),
                'arquivo': (it or {}).get('nome'),
                'bytes': (it or {}).get('bytes'),
                'quando': (it or {}).get('quando'),
                'por': (it or {}).get('por'),
                'versao': (it or {}).get('versao'),
                'url': ('/mandala-oficial/%s?v=%s' % (sid, it.get('versao'))) if it else None,
            })
        return jsonify({'slots': out, 'pode_editar': pode_editar(u),
                        'limite_mb': LIMITE_MB,
                        'formatos': 'PNG, JPG, WEBP, GIF, SVG ou PDF'})

    @app.route('/api/mandalas-oficiais/<slot>', methods=['POST'])
    def mandala_oficial_envia(slot):
        u, err = exigir()
        if err:
            return err
        if slot not in SLOT_IDS:
            return jsonify({'erro': 'mandala desconhecida'}), 404
        if not pode_editar(u):
            return jsonify({'erro': 'só o administrador troca a mandala oficial'}), 403
        arq = request.files.get('arquivo')
        if not arq or not arq.filename:
            return jsonify({'erro': 'nenhum arquivo recebido'}), 400
        nome = os.path.basename(arq.filename)[:120]
        ext = os.path.splitext(nome)[1].lower()
        if ext not in EXT_OK:
            return jsonify({'erro': 'formato não aceito (%s). Use %s.'
                            % (ext or 'sem extensão', ', '.join(EXT_OK))}), 400
        dados = arq.read()
        if not dados:
            return jsonify({'erro': 'arquivo vazio'}), 400
        if len(dados) > LIMITE_MB * 1024 * 1024:
            return jsonify({'erro': 'arquivo maior que %d MB' % LIMITE_MB}), 413

        h = hashlib.sha1(dados).hexdigest()[:10]
        interno = '%s-%s%s' % (slot, h, ext)
        destino = os.path.join(pasta, interno)
        with open(destino, 'wb') as f:
            f.write(dados)

        d = registro()
        anterior = (d['slots'].get(slot) or {}).get('arquivo')
        d['slots'][slot] = {
            'nome': nome, 'arquivo': interno, 'bytes': len(dados),
            'mime': arq.mimetype or mimetypes.guess_type(nome)[0] or 'application/octet-stream',
            'quando': agora(), 'por': u.get('nome') or u.get('login'),
            'versao': uuid.uuid4().hex[:8],   # quebra o cache do navegador
        }
        gravar_json(DB, d)
        # apaga o arquivo antigo só depois de gravar o novo
        if anterior and anterior != interno:
            try:
                p = os.path.join(pasta, anterior)
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        it = d['slots'][slot]
        return jsonify({'slot': slot, 'nome': it['nome'], 'bytes': it['bytes'],
                        'quando': it['quando'], 'por': it['por'],
                        'versao': it['versao'],
                        'url': '/mandala-oficial/%s?v=%s' % (slot, it['versao'])}), 201

    @app.route('/api/mandalas-oficiais/<slot>', methods=['DELETE'])
    def mandala_oficial_apaga(slot):
        u, err = exigir()
        if err:
            return err
        if slot not in SLOT_IDS:
            return jsonify({'erro': 'mandala desconhecida'}), 404
        if not pode_editar(u):
            return jsonify({'erro': 'só o administrador troca a mandala oficial'}), 403
        d = registro()
        it = (d.get('slots') or {}).get(slot)
        if it:
            d['slots'].pop(slot, None)
            gravar_json(DB, d)
            try:
                p = os.path.join(pasta, it.get('arquivo', ''))
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        return jsonify({'ok': True})

    @app.route('/mandala-oficial/<slot>')
    def mandala_oficial_imagem(slot):
        u, err = exigir()
        if err:
            return err
        if slot not in SLOT_IDS:
            abort(404)
        it = item(slot)
        if not it:
            abort(404)
        p = os.path.join(pasta, it.get('arquivo', ''))
        if not os.path.isfile(p):
            abort(404)
        resp = make_response(send_file(p, mimetype=it.get('mime'), conditional=True))
        # a versão vai na URL; ainda assim o navegador não deve guardar
        resp.headers['Cache-Control'] = 'private, max-age=300'
        resp.headers['X-Mandala-Versao'] = str(it.get('versao') or '')
        return resp

    return {'SLOTS': SLOTS, 'pasta': pasta, 'DB': DB}
