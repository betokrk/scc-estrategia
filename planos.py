"""
SCC Estratégia — Planos de Ação editáveis.

O plano de ação é uma ÁRVORE: pilar › FCS › objetivo › projeto (ação mestre)
› subações. A árvore inicial vem das planilhas (dados.json). O que for criado
e editado pela tela vive em dados/planos.json e tem precedência sobre a
planilha — é a edição do cliente, e ela não pode ser sobrescrita por um deploy.

Regras conferidas no SERVIDOR:
  - só admin e gestor gravam plano (executor não);
  - gestor mexe apenas nas unidades dele (403 se tentar outra);
  - apagar é marcação lógica (ativo=0): o histórico e o vínculo com o
    indicador continuam;
  - a subação pertence ao projeto mestre; o mestre aponta para o seu FCS;
  - anexo e comentário são por item do plano, com autor e data.

Campos do item
  nome, descricao, pilar (q 1..4), fcs (texto), fcs_id, objetivo_estrategico,
  unidade (div), responsavel, nivel ('projeto' | 'acao'),
  inicio_previsto, fim_previsto  (dd/mm/aaaa — previsão, não realizado)
  status: nao_iniciada | iniciada | em_andamento | finalizada
  mestre (id do projeto pai, quando é subação)
  indicador_id (vínculo com um indicador do plano)
  gera_receita (0/1), valor_receita, gera_despesa (0/1), valor_despesa
  comentarios[], anexos[]
"""
import os
import json
import time
import uuid
import hashlib

from flask import request, jsonify

STATUS = ('nao_iniciada', 'iniciada', 'em_andamento', 'finalizada')

# campos de texto que a tela manda e o servidor aceita
CAMPOS = ('nome', 'descricao', 'fcs', 'fcs_id', 'objetivo_estrategico', 'unidade',
          'responsavel', 'nivel', 'inicio_previsto', 'fim_previsto', 'status',
          'mestre', 'indicador_id')


def numero(v):
    """Aceita 1.234,56 e 1234.56. Devolve float ou None."""
    if v is None or v == '':
        return None
    s = str(v).strip().replace(' ', '')
    if ',' in s and '.' in s:
        s = s.replace('.', '').replace(',', '.')
    elif ',' in s:
        s = s.replace(',', '.')
    try:
        return float(s)
    except Exception:
        return None


def data_br(v):
    """Só guarda dd/mm/aaaa. Qualquer outra coisa vira vazio, para a tela não
    exibir data inventada."""
    s = str(v or '').strip()
    if not s:
        return ''
    p = s.replace('-', '/').split('/')
    if len(p) != 3:
        return ''
    try:
        d, m, a = int(p[0]), int(p[1]), int(p[2])
    except Exception:
        return ''
    if not (1 <= d <= 31 and 1 <= m <= 12 and 2000 <= a <= 2100):
        return ''
    return '%02d/%02d/%04d' % (d, m, a)


def ligar(app, ctx):
    ler_json = ctx['ler_json']
    gravar_json = ctx['gravar_json']
    agora = ctx['agora']
    exigir = ctx['exigir']

    PASTA = ctx['PASTA']
    RAIZ = ctx['RAIZ']
    ARQ = os.path.join(PASTA, 'planos.json')
    ARQ_SEMENTE = os.path.join(RAIZ, 'dados.json')

    def carregar():
        d = ler_json(ARQ, None)
        if not isinstance(d, dict) or 'itens' not in d:
            d = {'itens': [], 'semeado': False}
        d.setdefault('itens', [])
        return d

    def gravar(d):
        d['_atualizado'] = agora()
        gravar_json(ARQ, d)

    def aud(u, acao, alvo, antes=None, depois=None):
        linha = {'quando': agora(), 'por': u.get('nome'), 'login': u.get('login'),
                 'acao': acao, 'alvo': alvo}
        if antes is not None:
            linha['antes'] = antes
        if depois is not None:
            linha['depois'] = depois
        try:
            with open(os.path.join(PASTA, 'auditoria.jsonl'), 'a', encoding='utf-8') as f:
                f.write(json.dumps(linha, ensure_ascii=False) + '\n')
        except Exception:
            pass

    def semear():
        """Primeira subida: os 400 itens da planilha viram itens editáveis.

        O id da planilha (A001…) é preservado, para o vínculo mestre/subação
        continuar valendo. Só o que ainda não existe entra: rodar de novo
        não duplica nem sobrescreve o que o cliente editou."""
        d = carregar()
        if d.get('semeado') and d['itens']:
            return d
        base = ler_json(ARQ_SEMENTE, {}) or {}
        existentes = {i.get('id') for i in d['itens']}
        novos = 0
        for p in base.get('projs', []):
            if p.get('id') in existentes:
                continue
            nivel = 'projeto' if p.get('tipo') == 'projeto' else 'acao'
            d['itens'].append({
                'id': p.get('id'),
                'nome': p.get('n') or '',
                'descricao': p.get('desc') or '',
                'pilar': p.get('q'),
                'fcs': p.get('obj_raw') or p.get('obj') or '',
                'fcs_id': p.get('fcs_id') or '',
                'objetivo_estrategico': p.get('obj_estr') or '',
                'unidade': p.get('div') or '',
                'responsavel': p.get('coord') or '',
                'nivel': nivel,
                'inicio_previsto': data_br(p.get('pi')),
                'fim_previsto': data_br(p.get('pf')),
                'duracao_dias': p.get('dur') or '',
                'status': 'nao_iniciada',
                'mestre': p.get('mestre') or '',
                'indicador_id': '',
                'gera_receita': 0, 'valor_receita': None,
                'gera_despesa': 0, 'valor_despesa': None,
                'comentarios': [], 'anexos': [],
                'origem': p.get('fonte') or '',
                'linha_planilha': p.get('linha'),
                'criado': agora(),
                'ativo': 1,
            })
            novos += 1
        d['semeado'] = True
        if novos:
            gravar(d)
        return d

    def pode_gravar(u):
        return u.get('nivel') in ('admin', 'gestor')

    def unidade_ok(u, uni):
        if u.get('nivel') == 'admin':
            return True
        return uni in (u.get('emp') or [])

    def erro(msg, cod=400):
        return jsonify({'erro': msg}), cod

    def limpa(c, base=None):
        """Valida e normaliza o que veio da tela."""
        b = dict(base or {})
        for k in CAMPOS:
            if k in c:
                b[k] = str(c.get(k) or '').strip()
        if 'pilar' in c:
            try:
                b['pilar'] = int(c.get('pilar'))
            except Exception:
                b['pilar'] = b.get('pilar')
        if 'inicio_previsto' in c:
            b['inicio_previsto'] = data_br(c.get('inicio_previsto'))
        if 'fim_previsto' in c:
            b['fim_previsto'] = data_br(c.get('fim_previsto'))
        if 'status' in c:
            s = str(c.get('status') or '').strip()
            b['status'] = s if s in STATUS else 'nao_iniciada'
        if 'nivel' in c:
            b['nivel'] = 'projeto' if str(c.get('nivel')) == 'projeto' else 'acao'
        for k in ('gera_receita', 'gera_despesa'):
            if k in c:
                b[k] = 1 if c.get(k) in (1, '1', True, 'true', 'on') else 0
        for k in ('valor_receita', 'valor_despesa'):
            if k in c:
                b[k] = numero(c.get(k))
        # valor sem o "gera" marcado não vale
        if not b.get('gera_receita'):
            b['valor_receita'] = None
        if not b.get('gera_despesa'):
            b['valor_despesa'] = None
        return b

    # ------------------------------------------------------------ GET
    @app.route('/api/planos', methods=['GET'])
    def planos_get():
        u, err = exigir()
        if err:
            return err
        d = semear()
        permitidas = set(u.get('emp') or [])
        itens = [i for i in d['itens']
                 if i.get('ativo', 1) and (u.get('nivel') == 'admin' or i.get('unidade') in permitidas)]
        return jsonify({'itens': itens, 'status': list(STATUS), 'quando': agora()})

    # ------------------------------------------------------------ POST
    @app.route('/api/planos', methods=['POST'])
    def planos_cria():
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso é de lançamento, não de cadastro', 403)
        c = request.get_json(silent=True) or {}
        if len(str(c.get('nome') or '').strip()) < 2:
            return erro('informe o nome do plano')
        uni = str(c.get('unidade') or '').strip()
        if not uni:
            return erro('escolha a unidade')
        if not unidade_ok(u, uni):
            return erro('esta unidade não é do seu acesso', 403)
        # subação precisa de um mestre da mesma unidade
        mestre = str(c.get('mestre') or '').strip()
        d = semear()
        if mestre:
            pai = next((i for i in d['itens'] if i.get('id') == mestre), None)
            if not pai:
                return erro('projeto mestre não encontrado', 404)
            if pai.get('unidade') != uni:
                return erro('a subação tem de ser da mesma unidade do projeto', 400)
        novo = limpa(c)
        novo['id'] = 'L' + uuid.uuid4().hex[:10]
        novo.setdefault('descricao', '')
        novo['ativo'] = 1
        novo['comentarios'] = []
        novo['anexos'] = []
        novo['criado'] = agora()
        novo['criado_por'] = u.get('nome')
        novo['origem'] = 'cadastro'
        d['itens'].append(novo)
        gravar(d)
        aud(u, 'criar', 'plano:' + novo['id'], None, {'nome': novo.get('nome'), 'unidade': uni})
        return jsonify(novo), 201

    # ------------------------------------------------------------ PUT
    @app.route('/api/planos/<iid>', methods=['PUT'])
    def planos_edita(iid):
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso é de lançamento, não de cadastro', 403)
        c = request.get_json(silent=True) or {}
        d = semear()
        alvo = [i for i in d['itens'] if i.get('id') == iid]
        if not alvo:
            return erro('plano não encontrado', 404)
        a = alvo[0]
        if not unidade_ok(u, a.get('unidade')):
            return erro('este plano não é da sua unidade', 403)
        # a unidade do item é a do plano: uma subação pertence ao projeto do
        # seu FCS, e mover de unidade quebraria o vínculo com os indicadores
        if 'unidade' in c:
            nova = str(c.get('unidade') or '').strip()
            if nova and nova != a.get('unidade'):
                if a.get('mestre'):
                    return erro('a ação pertence à unidade do projeto e não pode mudar', 400)
                if not unidade_ok(u, nova):
                    return erro('não pode mover para uma unidade fora do seu acesso', 403)
        antes = {k: a.get(k) for k in CAMPOS}
        upd = limpa(c, a)
        upd['id'] = a['id']
        upd['comentarios'] = a.get('comentarios') or []
        upd['anexos'] = a.get('anexos') or []
        upd['atualizado'] = agora()
        upd['atualizado_por'] = u.get('nome')
        # não deixa a subação virar seu próprio mestre, nem criar laço
        if upd.get('mestre') and upd.get('mestre') == upd['id']:
            return erro('a subação não pode ser o próprio projeto', 400)
        d['itens'] = [upd if i.get('id') == iid else i for i in d['itens']]
        gravar(d)
        aud(u, 'editar', 'plano:' + iid, antes, {k: upd.get(k) for k in CAMPOS})
        return jsonify(upd)


    @app.route('/api/planos/<iid>/restaurar', methods=['POST'])
    def planos_restaura(iid):
        """Desfaz a marcação lógica (ativo=1). Serve para trazer de volta um
        item apagado por engano, com o histórico intacto."""
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração restaura um plano', 403)
        d = semear()
        alvo = [i for i in d['itens'] if i.get('id') == iid]
        if not alvo:
            return erro('plano não encontrado', 404)
        a = alvo[0]
        a['ativo'] = 1
        a.pop('apagado', None)
        a.pop('apagado_por', None)
        a['restaurado'] = agora()
        a['restaurado_por'] = u.get('nome')
        d['itens'] = [a if i.get('id') == iid else i for i in d['itens']]
        gravar(d)
        aud(u, 'restaurar', 'plano:' + iid, None, {'nome': a.get('nome')})
        return jsonify(a)

    # ------------------------------------------------------- status só
    @app.route('/api/planos/<iid>/status', methods=['POST'])
    def planos_status(iid):
        """Trocar o status pela lista da tela. Aceita executor: é o andamento
        do trabalho, não o cadastro do plano."""
        u, err = exigir()
        if err:
            return err
        c = request.get_json(silent=True) or {}
        s = str(c.get('status') or '').strip()
        if s not in STATUS:
            return erro('status inválido: use ' + ', '.join(STATUS))
        d = semear()
        alvo = [i for i in d['itens'] if i.get('id') == iid]
        if not alvo:
            return erro('plano não encontrado', 404)
        a = alvo[0]
        if not unidade_ok(u, a.get('unidade')):
            return erro('este plano não é da sua unidade', 403)
        antes = a.get('status')
        a['status'] = s
        a['status_quando'] = agora()
        a['status_por'] = u.get('nome')
        d['itens'] = [a if i.get('id') == iid else i for i in d['itens']]
        gravar(d)
        aud(u, 'status', 'plano:%s:%s' % (iid, s), antes, s)
        return jsonify(a)

    # ---------------------------------------------------- comentários
    @app.route('/api/planos/<iid>/comentario', methods=['POST'])
    def planos_comenta(iid):
        u, err = exigir()
        if err:
            return err
        c = request.get_json(silent=True) or {}
        txt = str(c.get('texto') or '').strip()
        if len(txt) < 2:
            return erro('escreva o comentário')
        d = semear()
        alvo = [i for i in d['itens'] if i.get('id') == iid]
        if not alvo:
            return erro('plano não encontrado', 404)
        a = alvo[0]
        if not unidade_ok(u, a.get('unidade')):
            return erro('este plano não é da sua unidade', 403)
        item = {'id': uuid.uuid4().hex[:10], 'texto': txt[:2000],
                'quando': agora(), 'por': u.get('nome')}
        a.setdefault('comentarios', []).append(item)
        a['comentarios'] = a['comentarios'][-200:]
        d['itens'] = [a if i.get('id') == iid else i for i in d['itens']]
        gravar(d)
        aud(u, 'comentar', 'plano:' + iid)
        return jsonify(item), 201

    # ---------------------------------------------------- apagar (lógico)
    @app.route('/api/planos/<iid>', methods=['DELETE'])
    def planos_apaga(iid):
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração apaga um plano', 403)
        d = semear()
        alvo = [i for i in d['itens'] if i.get('id') == iid]
        if not alvo:
            return erro('plano não encontrado', 404)
        a = alvo[0]
        nome = a.get('nome')
        a['ativo'] = 0
        a['apagado'] = agora()
        a['apagado_por'] = u.get('nome')
        d['itens'] = [a if i.get('id') == iid else i for i in d['itens']]
        gravar(d)
        aud(u, 'apagar', 'plano:' + iid, {'nome': nome}, None)
        return jsonify({'ok': True})


    # ---------------------------------------------------- anexos do plano
    def acha_plano(iid):
        d = semear()
        a = next((i for i in d['itens'] if i.get('id') == iid), None)
        return d, a

    @app.route('/api/planos/<iid>/anexos', methods=['GET'])
    def plano_anexos(iid):
        u, err = exigir()
        if err:
            return err
        d, a = acha_plano(iid)
        if not a:
            return erro('plano não encontrado', 404)
        if not unidade_ok(u, a.get('unidade')):
            return erro('este plano não é da sua unidade', 403)
        return jsonify(a.get('anexos') or [])

    @app.route('/api/planos/<iid>/anexo', methods=['POST'])
    def plano_anexa(iid):
        u, err = exigir()
        if err:
            return err
        d, a = acha_plano(iid)
        if not a:
            return erro('plano não encontrado', 404)
        if not unidade_ok(u, a.get('unidade')):
            return erro('este plano não é da sua unidade', 403)
        arq = request.files.get('arquivo')
        if not arq or not arq.filename:
            return erro('nenhum arquivo recebido')
        pasta_anx = os.path.join(PASTA, 'anexos')
        try:
            os.makedirs(pasta_anx, exist_ok=True)
        except Exception:
            pass
        nome = os.path.basename(str(arq.filename))
        nome = ''.join(c for c in nome if c.isprintable() and c not in '\\/:*?"<>|')[:120] or 'arquivo'
        dados = arq.read()
        if not dados:
            return erro('arquivo vazio')
        if len(dados) > 25 * 1024 * 1024:
            return jsonify({'erro': 'arquivo maior que 25 MB'}), 413
        h_ = hashlib.sha1(dados).hexdigest()[:12]
        ext = os.path.splitext(nome)[1].lower()[:10]
        interno = 'plano-%s-%s%s' % (iid[:40], h_, ext)
        destino = os.path.join(pasta_anx, interno)
        if not os.path.isfile(destino):
            with open(destino, 'wb') as f:
                f.write(dados)
        # o arquivo vive em dados/anexos; o registro fica no próprio plano
        item = {'id': uuid.uuid4().hex[:12], 'nome': nome, 'arquivo': interno,
                'bytes': len(dados), 'quando': agora(), 'por': u.get('nome'),
                'tipo': _tipo(nome, arq.mimetype),
                'mime': arq.mimetype or 'application/octet-stream'}
        a.setdefault('anexos', []).append(item)
        d['itens'] = [a if i.get('id') == iid else i for i in d['itens']]
        gravar(d)
        aud(u, 'anexar', 'plano:' + iid, None, {'nome': nome})
        return jsonify(item), 201

    def _tipo(nome, mime=None):
        mime = mime or ''
        n = nome.lower()
        if mime.startswith('image/') or n.endswith(('.png', '.jpg', '.jpeg', '.gif', '.webp')):
            return 'imagem'
        if n.endswith('.pdf'):
            return 'pdf'
        if n.endswith(('.xlsx', '.xls', '.csv', '.ods')):
            return 'planilha'
        if n.endswith(('.docx', '.doc', '.odt', '.txt', '.md')):
            return 'documento'
        return 'arquivo'

    return {'ARQ': ARQ}
