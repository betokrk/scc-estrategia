#!/usr/bin/env python3
"""
Personalização do Login — a imagem de fundo da tela de entrada.

Pedido do dono (16/12): em Parâmetros (aqui, Configurações) uma aba
"Personalização do Login" onde ele anexa uma imagem do computador, vê,
substitui e remove. A imagem salva passa a ser o fundo do login para TODOS
os usuários, de forma responsiva, com os campos de usuário e senha legíveis.
Sem imagem, o login fica exatamente como é hoje.

Regras que este arquivo garante:
  · só o ADMIN troca (o servidor recusa; a tela só esconde o botão);
  · a imagem sobrevive a sair do sistema / reiniciar (fica no volume);
  · remover volta ao fundo padrão (o padrão é não ter imagem);
  · o login em si NÃO muda: mesmas rotas, mesmo formulário, mesma sessão.

  GET    /api/login-personalizacao           o que está anexado (logado)
  POST   /api/login-personalizacao           envia/substitui (admin)
  DELETE /api/login-personalizacao           remove e volta ao padrão (admin)
  GET    /login-fundo?v=<versao>             serve a imagem — PÚBLICO,
                                             porque a tela de login é pública
"""
import os
import uuid
import hashlib
import mimetypes

from flask import request, jsonify, send_file, abort, make_response

LIMITE_MB = 25
EXT_OK = ('.png', '.jpg', '.jpeg', '.webp', '.gif')
FORMATOS = 'PNG, JPG, WEBP ou GIF'


def ligar(app, ctx):
    PASTA = ctx['PASTA']
    exigir = ctx['exigir']
    ler_json = ctx['ler_json']
    gravar_json = ctx['gravar_json']
    agora = ctx['agora']

    pasta = os.path.join(PASTA, 'login')
    os.makedirs(pasta, exist_ok=True)
    DB = os.path.join(PASTA, 'login-personalizacao.json')

    def registro():
        d = ler_json(DB, {})
        return d if isinstance(d, dict) else {}

    def pode_editar(u):
        """Só quem administra troca a cara do login — vale para todos."""
        return (u or {}).get('nivel') == 'admin'

    def atual():
        """A imagem vigente (ou None). É o que a tela de login consulta."""
        it = registro().get('fundo')
        if not it or not it.get('arquivo'):
            return None
        if not os.path.isfile(os.path.join(pasta, it['arquivo'])):
            return None
        return it

    def url_de(it):
        return '/login-fundo?v=%s' % it.get('versao') if it else None

    def css_do_fundo():
        """O CSS que a tela de login injeta.

        cover + center: a imagem cobre a tela em qualquer tamanho, sem
        esticar e sem faixa branca. O véu escuro por cima existe para o
        texto e os campos continuarem legíveis sobre QUALQUER foto — clara,
        escura ou cheia de detalhe.
        """
        it = atual()
        if not it:
            return '', ''
        u = url_de(it)
        # corpo com DUAS camadas de fundo: primeiro o véu, depois a foto.
        # Assim o texto e os campos têm contraste em qualquer imagem, e a
        # foto continua visível (não é um retângulo preto).
        # CONCATENAÇÃO, nunca %: a string tem '%' do CSS (45%, 100%) e o
        # formatador do Python explode com "unsupported format character".
        css = ('body{background:linear-gradient(180deg,rgba(7,12,13,.55) 0%,'
               'rgba(7,12,13,.72) 45%,rgba(7,12,13,.88) 100%),'
               'url("' + u + '") center center/cover no-repeat fixed, #070C0D}\n')
        return css, u

    @app.route('/api/login-personalizacao', methods=['GET'])
    def login_personalizacao():
        u, err = exigir()
        if err:
            return err
        it = atual()
        return jsonify({
            'tem': bool(it),
            'nome': (it or {}).get('nome'),
            'bytes': (it or {}).get('bytes'),
            'quando': (it or {}).get('quando'),
            'por': (it or {}).get('por'),
            'versao': (it or {}).get('versao'),
            'url': url_de(it),
            'pode_editar': pode_editar(u),
            'limite_mb': LIMITE_MB,
            'formatos': FORMATOS,
        })

    @app.route('/api/login-personalizacao', methods=['POST'])
    def login_personalizacao_envia():
        u, err = exigir()
        if err:
            return err
        if not pode_editar(u):
            return jsonify({'erro': 'só o administrador troca a imagem do login'}), 403
        arq = request.files.get('arquivo')
        if not arq or not arq.filename:
            return jsonify({'erro': 'nenhum arquivo recebido'}), 400
        nome = os.path.basename(arq.filename)[:120]
        ext = os.path.splitext(nome)[1].lower()
        if ext not in EXT_OK:
            return jsonify({'erro': 'formato não aceito (%s). Use %s.'
                            % (ext or 'sem extensão', FORMATOS)}), 400
        dados_arq = arq.read()
        if not dados_arq:
            return jsonify({'erro': 'arquivo vazio'}), 400
        if len(dados_arq) > LIMITE_MB * 1024 * 1024:
            return jsonify({'erro': 'arquivo maior que %d MB' % LIMITE_MB}), 413

        h = hashlib.sha1(dados_arq).hexdigest()[:10]
        interno = 'login-%s%s' % (h, ext)
        with open(os.path.join(pasta, interno), 'wb') as f:
            f.write(dados_arq)

        d = registro()
        anterior = (d.get('fundo') or {}).get('arquivo')
        d['fundo'] = {
            'nome': nome, 'arquivo': interno, 'bytes': len(dados_arq),
            'mime': arq.mimetype or mimetypes.guess_type(nome)[0] or 'image/png',
            'quando': agora(), 'por': u.get('nome') or u.get('login'),
            'versao': uuid.uuid4().hex[:8],   # troca a URL e vence o cache
        }
        gravar_json(DB, d)
        if anterior and anterior != interno:
            try:
                p = os.path.join(pasta, anterior)
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        it = d['fundo']
        return jsonify({'nome': it['nome'], 'bytes': it['bytes'], 'quando': it['quando'],
                        'por': it['por'], 'versao': it['versao'], 'url': url_de(it)}), 201

    @app.route('/api/login-personalizacao', methods=['DELETE'])
    def login_personalizacao_apaga():
        u, err = exigir()
        if err:
            return err
        if not pode_editar(u):
            return jsonify({'erro': 'só o administrador troca a imagem do login'}), 403
        d = registro()
        it = d.get('fundo')
        if it:
            d.pop('fundo', None)
            gravar_json(DB, d)
            try:
                p = os.path.join(pasta, it.get('arquivo', ''))
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        return jsonify({'ok': True})

    @app.route('/login-fundo')
    def login_fundo():
        """PÚBLICO de propósito: quem ainda não entrou precisa ver a imagem.

        Serve só a imagem de fundo; nenhum dado do sistema passa por aqui.
        """
        it = atual()
        if not it:
            abort(404)
        p = os.path.join(pasta, it['arquivo'])
        resp = make_response(send_file(p, mimetype=it.get('mime'), conditional=True))
        resp.headers['Cache-Control'] = 'public, max-age=600'
        resp.headers['X-Fundo-Versao'] = str(it.get('versao') or '')
        return resp

    return {'atual': atual, 'css_do_fundo': css_do_fundo, 'pasta': pasta, 'DB': DB}
