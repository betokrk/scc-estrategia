"""
SCC Estratégia — cadastros editáveis.

Tudo que antes era fixo no HTML passa a viver em dados/cadastros.json:
indicadores (criar, editar, apagar), objetivos, pilares, empresas,
unidades, pessoas e categorias/tags.

Regras que valem no SERVIDOR, não na tela:
  - só admin e gestor gravam cadastro (executor só lança valor);
  - gestor mexe apenas nas empresas dele (403 se tentar outra);
  - apagar indicador é marcação lógica (ativo=0), para não sumir histórico;
  - toda escrita deixa registro em dados/auditoria.jsonl (quem, quando, o quê).
"""
import os
import json
import time
import uuid

from flask import request, jsonify

pasta = os.environ.get('FCA_PASTA', '')


def ligar(app, ctx):
    """ctx traz o que já existe no servidor: ler_json, gravar_json, agora,
    exigir, usuario_do_pedido, PASTA, EMPRESAS, TELAS, carregar_dados."""
    ler_json = ctx['ler_json']
    gravar_json = ctx['gravar_json']
    agora = ctx['agora']
    exigir = ctx['exigir']

    PASTA = ctx['PASTA']
    ARQ = os.path.join(PASTA, 'cadastros.json')
    ARQ_AUD = os.path.join(PASTA, 'auditoria.jsonl')

    # ------------------------------------------------------------ estado
    def carregar():
        d = ler_json(ARQ, None)
        if not isinstance(d, dict):
            d = {}
        d.setdefault('indicadores', [])
        d.setdefault('objetivos', [])
        d.setdefault('pilares', [])
        d.setdefault('empresas', [])
        d.setdefault('unidades', [])
        d.setdefault('pessoas', [])
        d.setdefault('categorias', [])
        d.setdefault('config', {'moeda': 'R$', 'ano': 2026, 'metaMinima': 80})
        return d

    def gravar(d):
        d['_atualizado'] = agora()
        gravar_json(ARQ, d)

    def auditar(u, acao, alvo, antes=None, depois=None):
        linha = {'quando': agora(), 'por': u.get('nome'), 'login': u.get('login'),
                 'acao': acao, 'alvo': alvo}
        if antes is not None:
            linha['antes'] = antes
        if depois is not None:
            linha['depois'] = depois
        try:
            with open(ARQ_AUD, 'a', encoding='utf-8') as f:
                f.write(json.dumps(linha, ensure_ascii=False) + '\n')
        except Exception:
            pass

    def pode_gravar(u):
        return u.get('nivel') in ('admin', 'gestor')

    def empresa_permitida(u, emp):
        if u.get('nivel') == 'admin':
            return True
        return emp in (u.get('emp') or [])

    def erro(msg, cod=400):
        return jsonify({'erro': msg}), cod

    # ------------------------------------------------------------ semente
    def semear():
        """Na primeira vez, popula o cadastro com o que veio do Scopi."""
        d = carregar()
        if d['indicadores']:
            return d
        dados = ler_json(os.path.join(ctx['RAIZ'], 'dados.json'), {}) or {}
        d['empresas'] = dados.get('empresas', [])
        d['objs2026'] = dados.get('objs2026', [])
        d['objs2027'] = dados.get('objs2027', [])
        # pilares e objetivos a partir dos 9 objetivos reais
        pil = [
            ('fin', 'Resultado financeiro', '#377d47', ['RENTABILIDADE', 'EBITDA', 'SUSTENTABILIDADE DO NEGÓCIO']),
            ('mer', 'Mercado e receita', '#2f6fa8', ['AUMENTAR FATURAMENTO']),
            ('pro', 'Processos e entrega', '#b8790a', ['ENTREGAS DE QUALIDADE',
             'TECNOLOGIA E SOLUÇÕES INOVADORAS',
             'MELHORAR A EFICIÊNCIA POR MEIO DA INTEGRAÇÃO DE SISTEMAS, PROCESSOS E PESSOAS']),
            ('pes', 'Pessoas e cultura', '#7b5ea7', ['ATRAIR E RETER TALENTOS',
             'DESENVOLVIMENTO DE COMPETENCIAS']),
        ]
        d['pilares'] = [{'id': a, 'nome': b, 'cor': c, 'ativo': 1} for a, b, c, _ in pil]
        objs = []
        for pid, _, _, lista in pil:
            for o in lista:
                objs.append({'id': 'o' + str(len(objs) + 1), 'nome': o, 'pilar': pid, 'ativo': 1})
        d['objetivos'] = objs
        d['unidades'] = [{'id': 'R$', 'nome': 'Real (R$)'}, {'id': '%', 'nome': 'Percentual (%)'},
                         {'id': 'qtd', 'nome': 'Quantidade'}, {'id': 'min', 'nome': 'Minutos'}]
        d['categorias'] = [{'id': 'c1', 'nome': 'Estratégico', 'cor': '#377d47'},
                           {'id': 'c2', 'nome': 'Operacional', 'cor': '#2f6fa8'},
                           {'id': 'c3', 'nome': 'Qualidade', 'cor': '#b8790a'},
                           {'id': 'c4', 'nome': 'Pessoas', 'cor': '#7b5ea7'}]
        pessoas = {}
        for i in dados.get('inds', []):
            for nm in (i.get('resp') or '').split(','):
                nm = nm.strip()
                if nm:
                    pessoas[nm] = pessoas.get(nm, 0) + 1
        d['pessoas'] = [{'id': 'p' + str(k), 'nome': nm, 'cargo': '', 'email': '', 'ativo': 1}
                        for k, nm in enumerate(sorted(pessoas), 1)]
        inds = []
        for i in dados.get('inds', []):
            inds.append({
                'id': str(i.get('cod')), 'cod': str(i.get('cod')), 'nome': i.get('n'),
                'objetivo': i.get('obj'), 'empresa': i.get('div'), 'unidade': i.get('un') or 'R$',
                'responsavel': (i.get('resp') or '').split(',')[0].strip(),
                'coordenador': i.get('coord') or '',
                'direcao': i.get('pol') or 'up',
                'frequencia': 'mensal', 'fonte': 'manual', 'categoria': 'c1',
                'tipo': 'percentual' if (i.get('un') == '%') else 'bruto',
                'modo': 'mes',
                'faixa_vermelho': '90', 'faixa_verde': '99', 'faixa_azul': '100',
                'ativo': 1, 'criado': agora(),
                'real': i.get('r', [None] * 12), 'meta': i.get('m', [None] * 12),
            })
        d['indicadores'] = inds
        gravar(d)
        return d

    # ------------------------------------------------------------ GET tudo
    @app.route('/api/cadastros', methods=['GET'])
    def cad_tudo():
        u, err = exigir()
        if err:
            return err
        d = semear()
        # faxina: série de exercício anterior que ficou VAZIA (sem meta e sem
        # realizado) não é histórico — é sobra de cadastro antigo. Some daqui.
        _mudou = False
        for _i in d.get('indicadores') or []:
            _anos = _i.get('anos') if isinstance(_i.get('anos'), dict) else {}
            for _k in [k for k in _anos
                       if int(k) < 2027
                       and not any(x is not None for x in (_anos[k].get('meta') or []))
                       and not any(x is not None for x in (_anos[k].get('real') or []))]:
                _anos.pop(_k, None)
                _mudou = True
            if _anos:
                _i['anos_disponiveis'] = sorted(int(x) for x in _anos)
        if _mudou:
            gravar(d)
        for i in d.get('indicadores') or []:
            if not i.get('tipo'):
                i['tipo'] = 'percentual' if i.get('unidade') == '%' else 'bruto'
            i.setdefault('modo', 'mes')
            i.setdefault('faixa_vermelho', '90')
            i.setdefault('faixa_verde', '99')
            i.setdefault('faixa_azul', '100')
        # série do ano pedido: ?ano=2027 devolve real/meta daquele ano,
        # e a lista de anos que o indicador tem (o seletor da tela)
        try:
            ano_ped = int(str(request.args.get('ano') or '0').strip()[:4]) or None
        except Exception:
            ano_ped = None
        for i in d.get('indicadores') or []:
            anos = i.get('anos') if isinstance(i.get('anos'), dict) else {}
            if i.get('real') or i.get('meta'):
                anos.setdefault('2026', {'real': list(i.get('real') or [None]*12),
                                         'meta': list(i.get('meta') or [None]*12)})
            if anos:
                i['anos'] = anos
            i['anos_disponiveis'] = sorted([int(k) for k in anos.keys()])
            if ano_ped:
                b = anos.get(str(ano_ped))
                i['real'] = (b or {}).get('real') or [None]*12
                i['meta'] = (b or {}).get('meta') or [None]*12
        permitidas = u.get('emp') or []
        if u.get('nivel') != 'admin':
            d['empresas'] = [e for e in d['empresas'] if e.get('id') in permitidas]
            d['indicadores'] = [i for i in d['indicadores'] if i.get('empresa') in permitidas]
        return jsonify(d)

    # ------------------------------------------------------------ INDICADOR
    CAMPOS_IND = ('nome', 'objetivo', 'empresa', 'unidade', 'responsavel', 'coordenador',
                  'direcao', 'frequencia', 'fonte', 'categoria', 'nota',
                  'tipo', 'faixa_vermelho', 'faixa_verde', 'faixa_azul', 'modo',
                  'descricao', 'formula', 'pilar', 'area')

    def normaliza_ind(c, base=None):
        b = dict(base or {})
        for k in CAMPOS_IND:
            if k in c:
                b[k] = str(c.get(k) or '').strip()
        if 'tipo' in c:
            b['tipo'] = 'percentual' if str(c.get('tipo')) == 'percentual' else 'bruto'
        if 'modo' in c:
            # mes  = o número lançado é o do mês
            # acum = o número lançado já é o acumulado do ano até aquele mês
            b['modo'] = 'acum' if str(c.get('modo')) == 'acum' else 'mes'
        for k in ('faixa_vermelho', 'faixa_verde', 'faixa_azul'):
            if k in c:
                try:
                    v = int(float(str(c.get(k)).replace(',', '.')))
                    b[k] = str(max(0, min(9999, v)))
                except Exception:
                    b[k] = '90' if k == 'faixa_vermelho' else ('99' if k == 'faixa_verde' else '100')
        # a série entra na chave do ANO (anos['2026'], anos['2027']…);
        # nada de um campo novo por ano dentro do indicador
        _ano = None
        if 'ano' in c:
            try:
                _ano = int(str(c.get('ano')).strip()[:4])
            except Exception:
                _ano = None
        # A SÉRIE DO EXERCÍCIO existe sempre que o ano é informado — mesmo sem
        # real/meta. Antes ela só nascia quando vinham os arrays, e o indicador
        # criado pelo formulário ficava sem 2027: caía em 2026 e aparecia como
        # "sem meta no ano" no painel.
        if _ano or (('real' in c and isinstance(c['real'], list))
                    or ('meta' in c and isinstance(c['meta'], list))):
            anos = b.get('anos') if isinstance(b.get('anos'), dict) else {}
            b['anos'] = anos
            k = str(_ano or 2027)
            b_ = anos.setdefault(k, {'real': [None] * 12, 'meta': [None] * 12})
            if 'real' in c and isinstance(c['real'], list):
                b_['real'] = [None if v in (None, '') else float(v) for v in c['real']][:12]
            if 'meta' in c and isinstance(c['meta'], list):
                b_['meta'] = [None if v in (None, '') else float(v) for v in c['meta']][:12]
            # o espelho antigo de 2026 saiu: o ambiente é só de 2027, e o
            # 'real'/'meta' de topo passa a ser o do ano pedido (o GET já faz)
            b['real'] = b_.get('real') or [None] * 12
            b['meta'] = b_.get('meta') or [None] * 12
            b['anos_disponiveis'] = sorted(int(x) for x in anos.keys())
        for k in ('real', 'meta'):
            b.setdefault(k, [None] * 12)
            while len(b[k]) < 12:
                b[k].append(None)
        return b

    @app.route('/api/indicador', methods=['POST'])
    def ind_cria():
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso é de lançamento, não de cadastro', 403)
        c = request.get_json(silent=True) or {}
        nome = str(c.get('nome') or '').strip()
        if len(nome) < 2:
            return erro('informe o nome do indicador')
        emp = str(c.get('empresa') or '').strip()
        if not emp:
            return erro('escolha a empresa')
        if not empresa_permitida(u, emp):
            return erro('esta empresa não é do seu acesso', 403)
        d = semear()
        novo = normaliza_ind(c)
        # o quadrante vem do objetivo (FCS) escolhido: é ele que amarra o
        # indicador novo à mandala. Sem isso o indicador nasce solto.
        q = c.get('q')
        if q is None:
            obj_nome = str(c.get('objetivo') or '').strip()
            achou = next((o for o in d.get('objetivos') or []
                          if o.get('nome') == obj_nome), None)
            if achou:
                q = achou.get('q')
                if not novo.get('pilar'):
                    novo['pilar'] = achou.get('pilar') or ''
        if q is not None:
            try:
                novo['q'] = int(q)
            except Exception:
                pass
        novo['id'] = 'i' + uuid.uuid4().hex[:10]
        novo['cod'] = novo.get('cod') or novo['id']
        novo['ativo'] = 1
        novo['criado'] = agora()
        novo['criado_por'] = u.get('nome')
        d['indicadores'].append(novo)
        gravar(d)
        auditar(u, 'criar', 'indicador:' + novo['id'], None, {'nome': novo['nome'], 'empresa': emp})
        return jsonify(novo), 201

    @app.route('/api/indicador/<iid>', methods=['PUT'])
    def ind_edita(iid):
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso é de lançamento, não de cadastro', 403)
        c = request.get_json(silent=True) or {}
        d = semear()
        alvo = [i for i in d['indicadores'] if i.get('id') == iid]
        if not alvo:
            return erro('indicador não encontrado', 404)
        a = alvo[0]
        # gestor só na empresa dele — e não pode mover para fora
        if not empresa_permitida(u, a.get('empresa')):
            return erro('este indicador não é da sua empresa', 403)
        antes = {k: a.get(k) for k in CAMPOS_IND}
        upd = normaliza_ind(c, a)
        if 'empresa' in c and not empresa_permitida(u, upd.get('empresa')):
            return erro('não pode mover para uma empresa fora do seu acesso', 403)
        if 'ativo' in c:
            upd['ativo'] = 1 if c.get('ativo') else 0
        upd['id'] = a['id']
        upd['cod'] = a.get('cod') or a['id']
        upd['atualizado'] = agora()
        upd['atualizado_por'] = u.get('nome')
        d['indicadores'] = [upd if i.get('id') == iid else i for i in d['indicadores']]
        gravar(d)
        auditar(u, 'editar', 'indicador:' + iid, antes, {k: upd.get(k) for k in CAMPOS_IND})
        return jsonify(upd)


    @app.route('/api/indicador/<iid>/renovar', methods=['POST'])
    def ind_renova(iid):
        """Cria a continuidade do indicador no exercício seguinte.

        REGRA: o ano anterior NÃO é tocado. A renovação cria a série do novo
        ano ao lado (anos['2028'] = {real: vazio, meta: vazia}) e devolve o
        indicador com o histórico intacto. Se a série do ano novo já existir,
        não sobrescreve: devolve ela como está.
        """
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso é de lançamento, não de cadastro', 403)
        c = request.get_json(silent=True) or {}
        try:
            de = int(str(c.get('de') or '').strip()[:4])
            para = int(str(c.get('para') or '').strip()[:4])
        except Exception:
            return erro('informe o ano de origem e o ano novo')
        if para <= de:
            return erro('o ano novo tem de ser depois de %d' % de)
        d = semear()
        alvo = [i for i in d['indicadores'] if i.get('id') == iid]
        if not alvo:
            return erro('indicador não encontrado', 404)
        a = alvo[0]
        if not empresa_permitida(u, a.get('empresa')):
            return erro('este indicador não é da sua empresa', 403)
        anos = a.get('anos') if isinstance(a.get('anos'), dict) else {}
        a['anos'] = anos
        criado = False
        if str(para) not in anos:
            anos[str(para)] = {'real': [None] * 12, 'meta': [None] * 12}
            criado = True
        a.setdefault('anos_disponiveis', sorted(int(k) for k in anos))
        a['anos_disponiveis'] = sorted(int(k) for k in anos)
        a['atualizado'] = agora()
        a['atualizado_por'] = u.get('nome')
        gravar(d)
        auditar(u, 'renovar', 'indicador:' + iid,
                {'anos': sorted(anos)}, {'novo_ano': para, 'criado': criado})
        return jsonify(a), (201 if criado else 200)

    @app.route('/api/indicador/<iid>', methods=['DELETE'])
    def ind_apaga(iid):
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração apaga um indicador', 403)
        d = semear()
        alvo = [i for i in d['indicadores'] if i.get('id') == iid]
        if not alvo:
            return erro('indicador não encontrado', 404)
        nome = alvo[0].get('nome')
        d['indicadores'] = [x for x in d['indicadores'] if x.get('id') != iid]
        gravar(d)
        auditar(u, 'apagar', 'indicador:' + iid, {'nome': nome}, None)
        return jsonify({'ok': True})


    def serie_do(a, ano, cria=True):
        """A série de UM indicador NAQUELE ano.

        O indicador é único (nasce uma vez) e a série de cada ano mora em
        a['anos'][ano] = {'real': [12], 'meta': [12]}. Assim 2033 não cria
        campo novo: é só mais uma chave. Os campos 'real'/'meta' antigos
        continuam valendo como 2026, para não perder o que já existe."""
        try:
            ano = int(ano)
        except Exception:
            ano = 2026
        if 'anos' not in a or not isinstance(a.get('anos'), dict):
            a['anos'] = {}
        # migração preguiçosa: o dado antigo vira a série de 2026
        if not a['anos'] and (a.get('real') or a.get('meta')):
            a['anos']['2026'] = {'real': list(a.get('real') or [None] * 12),
                                 'meta': list(a.get('meta') or [None] * 12)}
        k = str(ano)
        if k not in a['anos']:
            if not cria:
                return None
            a['anos'][k] = {'real': [None] * 12, 'meta': [None] * 12}
        b = a['anos'][k]
        for f in ('real', 'meta'):
            b.setdefault(f, [None] * 12)
            while len(b[f]) < 12:
                b[f].append(None)
        return b

    @app.route('/api/indicador/<iid>/valor', methods=['POST'])
    def ind_valor(iid):
        """Lançamento mensal. Executor pode, mas só na empresa dele."""
        u, err = exigir()
        if err:
            return err
        c = request.get_json(silent=True) or {}
        mes = c.get('mes')
        try:
            mes = int(mes)
        except (TypeError, ValueError):
            return erro('informe o mês (0 a 11)')
        if not 0 <= mes <= 11:
            return erro('mês fora da faixa')
        d = semear()
        alvo = [i for i in d['indicadores'] if i.get('id') == iid]
        if not alvo:
            return erro('indicador não encontrado', 404)
        a = alvo[0]
        if not empresa_permitida(u, a.get('empresa')):
            return erro('este indicador não é da sua empresa', 403)
        ano = c.get('ano') or c.get('_ano') or 2026
        serie = serie_do(a, ano)
        antes = serie['real'][mes]
        if 'valor' in c:
            v = c.get('valor')
            serie['real'][mes] = None if v in (None, '') else float(v)
        if 'meta' in c:
            v = c.get('meta')
            serie['meta'][mes] = None if v in (None, '') else float(v)
        a['atualizado'] = agora()
        a['atualizado_por'] = u.get('nome')
        if c.get('status'):
            a.setdefault('historico', []).append(
                {'quando': agora(), 'por': u.get('nome'), 'mes': mes,
                 'status': str(c.get('status'))[:20], 'comentario': str(c.get('comentario') or '')[:400]})
            a['historico'] = a['historico'][-60:]
        d['indicadores'] = [a if i.get('id') == iid else i for i in d['indicadores']]
        gravar(d)
        auditar(u, 'lancar', 'indicador:%s:%s-m%d' % (iid, ano, mes), antes, serie['real'][mes])
        return jsonify(a)

    # ------------------------------------------------------------ OBJETIVOS
    @app.route('/api/objetivo', methods=['POST'])
    def obj_cria():
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso não permite cadastrar', 403)
        c = request.get_json(silent=True) or {}
        nome = str(c.get('nome') or '').strip()
        if len(nome) < 2:
            return erro('informe o nome do objetivo')
        d = semear()
        o = {'id': 'o' + uuid.uuid4().hex[:8], 'nome': nome,
             'pilar': str(c.get('pilar') or (d['pilares'][0]['id'] if d['pilares'] else '')),
             'dono': str(c.get('dono') or ''), 'prazo': str(c.get('prazo') or ''),
             'descricao': str(c.get('descricao') or ''), 'ativo': 1, 'criado': agora()}
        d['objetivos'].append(o)
        gravar(d)
        auditar(u, 'criar', 'objetivo:' + o['id'], None, {'nome': nome})
        return jsonify(o), 201

    @app.route('/api/objetivo/<oid>', methods=['PUT'])
    def obj_edita(oid):
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso não permite editar', 403)
        c = request.get_json(silent=True) or {}
        d = semear()
        alvo = [o for o in d['objetivos'] if o.get('id') == oid]
        if not alvo:
            return erro('objetivo não encontrado', 404)
        a = alvo[0]
        antes = dict(a)
        for k in ('nome', 'pilar', 'dono', 'prazo', 'descricao'):
            if k in c:
                a[k] = str(c.get(k) or '')
        if 'ativo' in c:
            a['ativo'] = 1 if c.get('ativo') else 0
        a['atualizado'] = agora()
        d['objetivos'] = [a if o.get('id') == oid else o for o in d['objetivos']]
        gravar(d)
        auditar(u, 'editar', 'objetivo:' + oid, antes, a)
        return jsonify(a)

    @app.route('/api/objetivo/<oid>', methods=['DELETE'])
    def obj_apaga(oid):
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração apaga um objetivo', 403)
        d = semear()
        usado = [i.get('nome') for i in d['indicadores'] if i.get('objetivo') ==
                 next((o['nome'] for o in d['objetivos'] if o.get('id') == oid), None)]
        if usado:
            return erro('este objetivo tem %d indicador(es) ligado(s); mova antes de apagar' % len(usado), 409)
        d['objetivos'] = [o for o in d['objetivos'] if o.get('id') != oid]
        gravar(d)
        auditar(u, 'apagar', 'objetivo:' + oid)
        return jsonify({'ok': True})

    # ------------------------------------------------------------ PILAR
    @app.route('/api/pilar', methods=['POST'])
    def pil_cria():
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso não permite cadastrar', 403)
        c = request.get_json(silent=True) or {}
        nome = str(c.get('nome') or '').strip()
        if len(nome) < 2:
            return erro('informe o nome do pilar')
        d = semear()
        p = {'id': 'p' + uuid.uuid4().hex[:8], 'nome': nome,
             'cor': str(c.get('cor') or '#377d47'), 'ativo': 1}
        d['pilares'].append(p)
        gravar(d)
        auditar(u, 'criar', 'pilar:' + p['id'], None, {'nome': nome})
        return jsonify(p), 201

    @app.route('/api/pilar/<pid>', methods=['PUT'])
    def pil_edita(pid):
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso não permite editar', 403)
        c = request.get_json(silent=True) or {}
        d = semear()
        alvo = [p for p in d['pilares'] if p.get('id') == pid]
        if not alvo:
            return erro('pilar não encontrado', 404)
        a = alvo[0]
        antes = dict(a)
        for k in ('nome', 'cor'):
            if k in c:
                a[k] = str(c.get(k) or '')
        if 'ativo' in c:
            a['ativo'] = 1 if c.get('ativo') else 0
        d['pilares'] = [a if p.get('id') == pid else p for p in d['pilares']]
        gravar(d)
        auditar(u, 'editar', 'pilar:' + pid, antes, a)
        return jsonify(a)

    # ------------------------------------------------------------ EMPRESA
    @app.route('/api/empresa', methods=['POST'])
    def emp_cria():
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração cadastra empresa', 403)
        c = request.get_json(silent=True) or {}
        nome = str(c.get('nome') or '').strip()
        sigla = str(c.get('id') or '').strip().upper()[:6]
        if not nome or not sigla:
            return erro('informe nome e sigla')
        d = semear()
        if any(e.get('id') == sigla for e in d['empresas']):
            return erro('já existe empresa com a sigla ' + sigla)
        e = {'id': sigla, 'nome': nome,
             'curto': str(c.get('curto') or nome)[:18],
             'cor': str(c.get('cor') or '#377d47'), 'ativa': 1}
        d['empresas'].append(e)
        gravar(d)
        auditar(u, 'criar', 'empresa:' + sigla, None, {'nome': nome})
        return jsonify(e), 201

    @app.route('/api/empresa/<eid>', methods=['PUT'])
    def emp_edita(eid):
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração edita empresa', 403)
        c = request.get_json(silent=True) or {}
        d = semear()
        alvo = [e for e in d['empresas'] if e.get('id') == eid]
        if not alvo:
            return erro('empresa não encontrada', 404)
        a = alvo[0]
        for k in ('nome', 'curto', 'cor'):
            if k in c:
                a[k] = str(c.get(k) or '')
        if 'ativa' in c:
            a['ativa'] = 1 if c.get('ativa') else 0
        gravar(d)
        auditar(u, 'editar', 'empresa:' + eid, None, {'nome': a.get('nome')})
        return jsonify(a)

    # ------------------------------------------------------------ LISTAS SIMPLES
    @app.route('/api/lista/<tipo>', methods=['POST'])
    def lista_cria(tipo):
        u, err = exigir()
        if err:
            return err
        if not pode_gravar(u):
            return erro('seu acesso não permite cadastrar', 403)
        mapa = {'unidade': 'unidades', 'categoria': 'categorias',
                'pessoa': 'pessoas'}
        chave = mapa.get(tipo)
        if not chave:
            return erro('tipo desconhecido')
        c = request.get_json(silent=True) or {}
        nome = str(c.get('nome') or '').strip()
        if len(nome) < 1:
            return erro('informe o nome')
        d = semear()
        item = {'id': (str(c.get('id')) or '') if tipo == 'unidade' else 'x' + uuid.uuid4().hex[:6],
                'nome': nome}
        if tipo == 'categoria':
            item['cor'] = str(c.get('cor') or '#377d47')
        if tipo == 'pessoa':
            item['cargo'] = str(c.get('cargo') or '')
            item['email'] = str(c.get('email') or '')
            item['ativo'] = 1
        if tipo == 'unidade' and not item['id']:
            item['id'] = nome
        if any(x.get('nome') == nome for x in d[chave]):
            return erro('já existe')
        d[chave].append(item)
        gravar(d)
        auditar(u, 'criar', tipo + ':' + str(item.get('id')), None, {'nome': nome})
        return jsonify(item), 201


    # ------------------------------------------------------------ PILAR / EMPRESA
    @app.route('/api/pilar/<pid>', methods=['DELETE'])
    def pilar_apaga(pid):
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração apaga', 403)
        d = semear()
        usados = [o for o in d['objetivos'] if o.get('pilar') == pid]
        if usados:
            return erro('este pilar tem %d objetivo(s): mova-os antes de apagar' % len(usados), 409)
        antes = [x for x in d['pilares'] if str(x.get('id')) == pid]
        if not antes:
            return erro('pilar não encontrado', 404)
        d['pilares'] = [x for x in d['pilares'] if str(x.get('id')) != pid]
        gravar(d)
        auditar(u, 'apagar', 'pilar:' + pid, antes[0] if antes else None)
        return jsonify({'ok': True})

    @app.route('/api/empresa/<eid>', methods=['DELETE'])
    def empresa_apaga(eid):
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração apaga', 403)
        d = semear()
        n_ind = len([i for i in d['indicadores'] if i.get('empresa') == eid])
        if n_ind:
            return erro('esta empresa tem %d indicador(es): apague ou mova antes' % n_ind, 409)
        antes = [x for x in d['empresas'] if str(x.get('id')) == eid]
        if not antes:
            return erro('empresa não encontrada', 404)
        d['empresas'] = [x for x in d['empresas'] if str(x.get('id')) != eid]
        gravar(d)
        auditar(u, 'apagar', 'empresa:' + eid, antes[0] if antes else None)
        return jsonify({'ok': True})

    @app.route('/api/lista/<tipo>/<iid>', methods=['DELETE'])
    def lista_apaga(tipo, iid):
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração apaga', 403)
        mapa = {'unidade': 'unidades', 'categoria': 'categorias', 'pessoa': 'pessoas'}
        chave = mapa.get(tipo)
        if not chave:
            return erro('tipo desconhecido')
        d = semear()
        d[chave] = [x for x in d[chave] if str(x.get('id')) != iid]
        gravar(d)
        auditar(u, 'apagar', tipo + ':' + iid)
        return jsonify({'ok': True})

    # ------------------------------------------------------------ CONFIG
    @app.route('/api/config', methods=['POST'])
    def cfg_grava():
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração muda a configuração', 403)
        c = request.get_json(silent=True) or {}
        d = semear()
        cfg = d.get('config') or {}
        for k in ('moeda', 'ano', 'metaMinima', 'nomeSistema', 'subtitulo'):
            if k in c:
                cfg[k] = c.get(k)
        d['config'] = cfg
        gravar(d)
        auditar(u, 'config', 'config', None, cfg)
        return jsonify(cfg)

    # ------------------------------------------------------------ AUDITORIA
    @app.route('/api/auditoria')
    def ver_auditoria():
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração vê a auditoria', 403)
        linhas = []
        try:
            with open(ARQ_AUD, encoding='utf-8') as f:
                linhas = [json.loads(x) for x in f if x.strip()]
        except Exception:
            linhas = []
        return jsonify(list(reversed(linhas[-300:])))

    # ------------------------------------------------------------ IMPORTAR
    @app.route('/api/importar', methods=['POST'])
    def importar():
        """Recebe a planilha já convertida em JSON pelo navegador
        (linhas: [{nome, objetivo, empresa, unidade, meta:[12], real:[12]}]).
        Serve para trazer o Scopi de novo sem digitar."""
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração importa', 403)
        c = request.get_json(silent=True) or {}
        linhas = c.get('linhas') or []
        if not isinstance(linhas, list):
            return erro('formato inválido')
        d = semear()
        criados = atualizados = 0
        for ln in linhas[:2000]:
            nome = str(ln.get('nome') or '').strip()
            emp = str(ln.get('empresa') or '').strip()
            if not nome or not emp:
                continue
            obj = str(ln.get('objetivo') or '').strip()
            ex = next((i for i in d['indicadores']
                       if i.get('nome') == nome and i.get('empresa') == emp), None)
            novo = normaliza_ind({
                'nome': nome, 'objetivo': obj, 'empresa': emp,
                'unidade': ln.get('unidade') or 'R$',
                'real': ln.get('real'), 'meta': ln.get('meta')})
            novo['ativo'] = 1
            if ex:
                ex.update(novo)
                ex['id'] = ex.get('id') or ('i' + uuid.uuid4().hex[:10])
                atualizados += 1
            else:
                novo['id'] = 'i' + uuid.uuid4().hex[:10]
                novo['cod'] = novo['id']
                novo['criado'] = agora()
                d['indicadores'].append(novo)
                criados += 1
            if obj and not any(o.get('nome') == obj for o in d['objetivos']):
                d['objetivos'].append({'id': 'o' + uuid.uuid4().hex[:8], 'nome': obj,
                                       'pilar': d['pilares'][0]['id'] if d['pilares'] else '',
                                       'ativo': 1, 'criado': agora()})
        gravar(d)
        auditar(u, 'importar', 'planilha', None, {'criados': criados, 'atualizados': atualizados})
        return jsonify({'criados': criados, 'atualizados': atualizados,
                        'total': len(d['indicadores'])})

    # ------------------------------------------------------------ saude
    @app.route('/api/cadastros/saude')
    def cad_saude():
        d = semear()
        return jsonify({'ok': True, 'indicadores': len(d['indicadores']),
                        'objetivos': len(d['objetivos']), 'pilares': len(d['pilares']),
                        'empresas': len(d['empresas']), 'pessoas': len(d['pessoas']),
                        'atualizado': d.get('_atualizado')})

    return {'carregar': carregar, 'semear': semear}
