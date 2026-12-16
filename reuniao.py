"""
SCC Estratégia — Reunião mensal.

Calendário de reuniões, atas digitais e ações/encaminhamentos.

O que mora aqui:
  dados/reunioes.json
    {"reunioes": [...], "acoes": [...]}

Reunião
  id, serie_id, empresa, area, data (aaaa-mm-dd), inicio (HH:MM), fim, dia_int
  responsavel, participantes[], status (agendada|realizada|cancelada)
  recorrencia (unica|mensal), ata{}, criado/atualizado

Ata
  assuntos, consideracoes, decisoes, encaminhamentos
  status (rascunho|finalizada), finalizada_por, finalizada_quando
  historico[] com quem mudou o quê

Ação (registro ÚNICO: o encaminhamento não duplica)
  id, reuniao_origem, descricao, responsavel, prazo (dd/mm/aaaa)
  observacoes, indicador_id, plano_id, objetivo
  status (iniciada|em_andamento|concluida)
  acompanhamentos[] = [{reuniao_id, quando, por}]  ← vínculo, não cópia
  historico[] = [{quando, por, campo, de, para}]

Regras que valem no SERVIDOR:
  - empresa e área obrigatórias; data, hora e responsável obrigatórios;
  - a área tem de pertencer à empresa;
  - ação precisa de descrição, responsável e prazo;
  - atraso é calculado, nunca é status;
  - cancelar reunião não apaga ata nem ações;
  - encaminhar só cria vínculo com a próxima reunião da mesma empresa e área;
  - tudo deixa registro em dados/auditoria.jsonl.
"""
import os
import json
import re
import uuid

from flask import request, jsonify
from datetime import datetime, date, timedelta

STATUS_REUNIAO = ('agendada', 'realizada', 'cancelada')
STATUS_ACAO = ('iniciada', 'em_andamento', 'concluida')

# áreas de uma empresa que não declara áreas nos indicadores
AREAS_PADRAO = ['Direção', 'Comercial', 'Marketing', 'Administrativo/Financeiro',
                'Produto e Programação', 'Operações']


def num(v):
    try:
        return int(v)
    except Exception:
        return None


def data_iso(v):
    """Aceita aaaa-mm-dd e dd/mm/aaaa; devolve aaaa-mm-dd ou ''."""
    s = str(v or '').strip()
    if not s:
        return ''
    if re.match(r'^\d{4}-\d{2}-\d{2}$', s):
        return s
    m = re.match(r'^(\d{1,2})/(\d{1,2})/(\d{4})$', s)
    if m:
        return '%04d-%02d-%02d' % (int(m.group(3)), int(m.group(2)), int(m.group(1)))
    return ''


def data_br(iso):
    s = str(iso or '')
    if re.match(r'^\d{4}-\d{2}-\d{2}$', s):
        return '%s/%s/%s' % (s[8:10], s[5:7], s[0:4])
    return s


def hora_ok(v):
    s = str(v or '').strip()
    m = re.match(r'^(\d{1,2}):(\d{2})$', s)
    if not m:
        return ''
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mi <= 59):
        return ''
    return '%02d:%02d' % (h, mi)


def soma_meses(iso, n):
    """Mesmo dia no mês n à frente; se o mês não tiver o dia, usa o último."""
    a, m, d = int(iso[0:4]), int(iso[5:7]), int(iso[8:10])
    m += n
    a += (m - 1) // 12
    m = (m - 1) % 12 + 1
    ultimo = [31, 29 if (a % 4 == 0 and (a % 100 != 0 or a % 400 == 0)) else 28,
              31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return '%04d-%02d-%02d' % (a, m, min(d, ultimo))


def ligar(app, ctx):
    ler_json = ctx['ler_json']
    gravar_json = ctx['gravar_json']
    agora = ctx['agora']
    exigir = ctx['exigir']

    PASTA = ctx['PASTA']
    RAIZ = ctx['RAIZ']
    ARQ = os.path.join(PASTA, 'reunioes.json')

    def carregar():
        d = ler_json(ARQ, None)
        if not isinstance(d, dict):
            d = {}
        d.setdefault('reunioes', [])
        d.setdefault('acoes', [])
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

    def erro(msg, cod=400):
        return jsonify({'erro': msg}), cod

    def empresas():
        """Empresas do planejamento e as áreas de cada uma (dos indicadores)."""
        d = ler_json(os.path.join(RAIZ, 'dados.json'), {}) or {}
        emp = d.get('empresas') or []
        areas = {}
        for i in d.get('inds') or []:
            a = (i.get('area') or '').strip()
            if a:
                areas.setdefault(i.get('div'), set()).add(a)
        out = []
        for e in emp:
            lista = sorted(areas.get(e.get('id')) or []) or AREAS_PADRAO
            out.append({'id': e.get('id'), 'nome': e.get('nome'),
                        'curto': e.get('curto') or e.get('nome'), 'cor': e.get('cor'),
                        'areas': lista})
        return out

    def pode(u):
        # agendar/editar reunião e ata: admin e gestor
        return u.get('nivel') in ('admin', 'gestor')

    def emp_ok(u, emp):
        if u.get('nivel') == 'admin':
            return True
        return emp in (u.get('emp') or [])

    def limpa_reuniao(c, base=None):
        b = dict(base or {})
        for k in ('empresa', 'area', 'responsavel', 'recorrencia'):
            if k in c:
                b[k] = str(c.get(k) or '').strip()
        if 'data' in c:
            b['data'] = data_iso(c.get('data'))
        for k in ('inicio', 'fim'):
            if k in c:
                b[k] = hora_ok(c.get(k))
        if 'participantes' in c:
            ps = c.get('participantes') or []
            if isinstance(ps, str):
                ps = [x.strip() for x in ps.split(',')]
            b['participantes'] = [str(x).strip() for x in ps if str(x).strip()][:40]
        if 'recorrencia' in c:
            b['recorrencia'] = 'mensal' if str(c['recorrencia']) == 'mensal' else 'unica'
        if 'status' in c:
            s = str(c.get('status') or '').strip()
            if s in STATUS_REUNIAO:
                b['status'] = s
        return b

    def acha_reuniao(d, rid):
        return next((r for r in d['reunioes'] if r.get('id') == rid), None)

    def acha_acao(d, aid):
        return next((a for a in d['acoes'] if a.get('id') == aid), None)

    # ------------------------------------------------------------ GET base
    @app.route('/api/reunioes/meta', methods=['GET'])
    def reu_meta():
        """Empresas, áreas, usuários e status: o que a tela precisa para montar
        o formulário sem inventar lista."""
        u, err = exigir()
        if err:
            return err
        return jsonify({'empresas': empresas(),
                        'status_reuniao': list(STATUS_REUNIAO),
                        'status_acao': list(STATUS_ACAO),
                        'hoje': date.today().isoformat()})

    @app.route('/api/reunioes', methods=['GET'])
    def reu_lista():
        u, err = exigir()
        if err:
            return err
        d = carregar()
        rs = [r for r in d['reunioes'] if emp_ok(u, r.get('empresa'))]
        # quantas ações em cada reunião (origem) e quantas acompanhadas
        por = {}
        for a in d['acoes']:
            por.setdefault(a.get('reuniao_origem'), []).append(a)
            for ac in a.get('acompanhamentos') or []:
                por.setdefault(ac.get('reuniao_id'), []).append(a)
        for r in rs:
            lst = por.get(r.get('id')) or []
            r['_acoes'] = len({x['id'] for x in lst})
            r['_pend'] = len({x['id'] for x in lst if x.get('status') != 'concluida'})
        return jsonify({'reunioes': rs, 'acoes': [a for a in d['acoes']
                                                  if emp_ok(u, a.get('empresa'))],
                        'quando': agora()})

    # ------------------------------------------------------- agendar
    @app.route('/api/reunioes', methods=['POST'])
    def reu_cria():
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite agendar reunião', 403)
        c = request.get_json(silent=True) or {}
        r = limpa_reuniao(c)
        if not r.get('empresa'):
            return erro('escolha a empresa')
        if not r.get('area'):
            return erro('escolha a área')
        if not emp_ok(u, r['empresa']):
            return erro('esta empresa não é do seu acesso', 403)
        e = next((x for x in empresas() if x['id'] == r['empresa']), None)
        if e and r['area'] not in e['areas']:
            return erro('esta área não pertence à empresa escolhida')
        if not r.get('data'):
            return erro('informe a data da reunião')
        if not r.get('inicio'):
            return erro('informe o horário de início')
        if not r.get('responsavel'):
            return erro('informe o responsável pela reunião')
        d = carregar()
        qtd = 12 if r.get('recorrencia') == 'mensal' else 1
        serie = 'S' + uuid.uuid4().hex[:8]
        criadas = []
        for k in range(qtd):
            dia = soma_meses(r['data'], k)
            # não permitir duplicidade: mesma empresa+área+dia+hora+responsável
            ja = next((x for x in d['reunioes']
                       if x.get('empresa') == r['empresa'] and x.get('area') == r['area']
                       and x.get('data') == dia and x.get('inicio') == r['inicio']
                       and x.get('status') != 'cancelada'), None)
            if ja:
                continue
            item = {'id': 'R' + uuid.uuid4().hex[:10], 'serie_id': serie,
                    'empresa': r['empresa'], 'area': r['area'],
                    'data': dia, 'inicio': r['inicio'], 'fim': r.get('fim') or '',
                    'responsavel': r['responsavel'],
                    'participantes': r.get('participantes') or [],
                    'status': 'agendada',
                    'recorrencia': r.get('recorrencia') or 'unica',
                    'ata': {'assuntos': '', 'consideracoes': '', 'decisoes': '',
                            'encaminhamentos': '', 'status': 'rascunho'},
                    'criado': agora(), 'criado_por': u.get('nome')}
            d['reunioes'].append(item)
            criadas.append(item)
        if not criadas:
            return erro('já existe reunião desta área nesse dia e horário')
        gravar(d)
        aud(u, 'agendar', 'reuniao:' + serie, None,
            {'n': len(criadas), 'empresa': r['empresa'], 'area': r['area']})
        return jsonify({'criadas': criadas, 'serie_id': serie}), 201

    @app.route('/api/reunioes/<rid>', methods=['PUT'])
    def reu_edita(rid):
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar reunião', 403)
        c = request.get_json(silent=True) or {}
        d = carregar()
        a = acha_reuniao(d, rid)
        if not a:
            return erro('reunião não encontrada', 404)
        if not emp_ok(u, a.get('empresa')):
            return erro('esta reunião não é da sua empresa', 403)
        antes = {k: a.get(k) for k in ('data', 'inicio', 'fim', 'responsavel', 'area', 'participantes')}
        upd = limpa_reuniao(c, a)
        upd['id'] = a['id']
        upd['serie_id'] = a.get('serie_id') or a['id']
        upd['ata'] = a.get('ata') or {}
        upd['atualizado'] = agora()
        upd['atualizado_por'] = u.get('nome')
        d['reunioes'] = [upd if x.get('id') == rid else x for x in d['reunioes']]
        gravar(d)
        aud(u, 'editar', 'reuniao:' + rid, antes,
            {k: upd.get(k) for k in ('data', 'inicio', 'fim', 'responsavel', 'area')})
        return jsonify(upd)

    @app.route('/api/reunioes/<rid>/cancelar', methods=['POST'])
    def reu_cancela(rid):
        """Cancelar não apaga: a reunião e a ata continuam no histórico."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite cancelar reunião', 403)
        c = request.get_json(silent=True) or {}
        d = carregar()
        a = acha_reuniao(d, rid)
        if not a:
            return erro('reunião não encontrada', 404)
        if not emp_ok(u, a.get('empresa')):
            return erro('esta reunião não é da sua empresa', 403)
        alvo = d['reunioes']
        if c.get('serie') or c.get('toda') == 1:
            serie = a.get('serie_id') or a['id']
            for x in alvo:
                if (x.get('serie_id') or x['id']) == serie and x.get('status') != 'cancelada':
                    x['status'] = 'cancelada'
                    x['cancelado'] = agora()
                    x['cancelado_por'] = u.get('nome')
        else:
            a['status'] = 'cancelada'
            a['cancelado'] = agora()
            a['cancelado_por'] = u.get('nome')
        gravar(d)
        aud(u, 'cancelar', 'reuniao:' + rid)
        return jsonify({'ok': True})

    # ------------------------------------------------------------ ata
    @app.route('/api/reunioes/<rid>/ata', methods=['POST'])
    def reu_ata(rid):
        u, err = exigir()
        if err:
            return err
        c = request.get_json(silent=True) or {}
        d = carregar()
        a = acha_reuniao(d, rid)
        if not a:
            return erro('reunião não encontrada', 404)
        if not emp_ok(u, a.get('empresa')):
            return erro('esta reunião não é da sua empresa', 403)
        ata = a.get('ata') or {}
        finalizada = (ata.get('status') == 'finalizada')
        # finalizada só muda por admin/gestor, e fica registrado
        if finalizada and not pode(u):
            return erro('a ata está finalizada: só quem cadastra pode corrigir', 403)
        mudou = False
        for k in ('assuntos', 'consideracoes', 'decisoes', 'encaminhamentos'):
            if k in c:
                novo = str(c.get(k) or '')
                if novo != (ata.get(k) or ''):
                    ata.setdefault('historico', []).append(
                        {'quando': agora(), 'por': u.get('nome'), 'campo': k})
                    ata['historico'] = ata['historico'][-100:]
                    ata[k] = novo
                    mudou = True
        if c.get('finalizar'):
            if not (str(ata.get('assuntos') or '').strip()
                    or str(ata.get('decisoes') or '').strip()):
                return erro('escreva ao menos os assuntos discutidos ou as decisões')
            ata['status'] = 'finalizada'
            ata['finalizada_por'] = u.get('nome')
            ata['finalizada_quando'] = agora()
            mudou = True
            # reunião com ata finalizada é reunião realizada
            if a.get('status') == 'agendada':
                a['status'] = 'realizada'
        elif c.get('reabrir'):
            ata['status'] = 'rascunho'
            ata.pop('finalizada_por', None)
            ata.pop('finalizada_quando', None)
            mudou = True
        else:
            ata['salvo_por'] = u.get('nome')
            ata['salvo_quando'] = agora()
        a['ata'] = ata
        a['atualizado'] = agora()
        d['reunioes'] = [a if x.get('id') == rid else x for x in d['reunioes']]
        gravar(d)
        aud(u, 'ata', 'reuniao:' + rid, None, {'status': ata.get('status'), 'mudou': mudou})
        return jsonify(a)

    # ------------------------------------------------------------ ações
    @app.route('/api/reunioes/<rid>/acoes', methods=['POST'])
    def reu_acao_cria(rid):
        u, err = exigir()
        if err:
            return err
        c = request.get_json(silent=True) or {}
        d = carregar()
        r = acha_reuniao(d, rid)
        if not r:
            return erro('reunião não encontrada', 404)
        if not emp_ok(u, r.get('empresa')):
            return erro('esta reunião não é da sua empresa', 403)
        desc = str(c.get('descricao') or '').strip()
        resp = str(c.get('responsavel') or '').strip()
        prazo = data_iso(c.get('prazo'))
        if len(desc) < 3:
            return erro('descreva a ação')
        if not resp:
            return erro('informe o responsável pela ação')
        if not prazo:
            return erro('informe o prazo de conclusão')
        item = {'id': 'AC' + uuid.uuid4().hex[:9],
                'reuniao_origem': rid,
                'empresa': r.get('empresa'), 'area': r.get('area'),
                'descricao': desc, 'responsavel': resp, 'prazo': prazo,
                'observacoes': str(c.get('observacoes') or ''),
                'indicador_id': str(c.get('indicador_id') or ''),
                'plano_id': str(c.get('plano_id') or ''),
                'objetivo': str(c.get('objetivo') or ''),
                'status': 'iniciada',
                'acompanhamentos': [],
                'historico': [{'quando': agora(), 'por': u.get('nome'),
                               'campo': 'criada', 'de': '', 'para': ''}],
                'criado': agora(), 'criado_por': u.get('nome')}
        d['acoes'].append(item)
        gravar(d)
        aud(u, 'criar', 'acao:' + item['id'], None, {'desc': desc[:60], 'reuniao': rid})
        return jsonify(item), 201

    @app.route('/api/acoes/<aid>', methods=['PUT'])
    def reu_acao_edita(aid):
        u, err = exigir()
        if err:
            return err
        c = request.get_json(silent=True) or {}
        d = carregar()
        a = acha_acao(d, aid)
        if not a:
            return erro('ação não encontrada', 404)
        if not emp_ok(u, a.get('empresa')):
            return erro('esta ação não é da sua empresa', 403)
        hist = a.setdefault('historico', [])
        for k in ('descricao', 'responsavel', 'observacoes', 'indicador_id', 'plano_id', 'objetivo'):
            if k in c:
                novo = str(c.get(k) or '').strip()
                if novo != (a.get(k) or ''):
                    hist.append({'quando': agora(), 'por': u.get('nome'),
                                 'campo': k, 'de': a.get(k) or '', 'para': novo})
                    a[k] = novo
        if 'prazo' in c:
            novo = data_iso(c.get('prazo'))
            if not novo:
                return erro('prazo inválido: use dd/mm/aaaa')
            if novo != a.get('prazo'):
                hist.append({'quando': agora(), 'por': u.get('nome'),
                             'campo': 'prazo', 'de': a.get('prazo') or '', 'para': novo})
                a['prazo'] = novo
        a['historico'] = hist[-200:]
        a['atualizado'] = agora()
        d['acoes'] = [a if x.get('id') == aid else x for x in d['acoes']]
        gravar(d)
        aud(u, 'editar', 'acao:' + aid)
        return jsonify(a)

    @app.route('/api/acoes/<aid>/status', methods=['POST'])
    def reu_acao_status(aid):
        u, err = exigir()
        if err:
            return err
        c = request.get_json(silent=True) or {}
        s = str(c.get('status') or '').strip()
        if s not in STATUS_ACAO:
            return erro('status inválido: use ' + ', '.join(STATUS_ACAO))
        d = carregar()
        a = acha_acao(d, aid)
        if not a:
            return erro('ação não encontrada', 404)
        if not emp_ok(u, a.get('empresa')):
            return erro('esta ação não é da sua empresa', 403)
        antes = a.get('status')
        a['status'] = s
        a.setdefault('historico', []).append(
            {'quando': agora(), 'por': u.get('nome'), 'campo': 'status',
             'de': antes or '', 'para': s})
        a['historico'] = a['historico'][-200:]
        if s == 'concluida':
            a['concluida_quando'] = agora()
        else:
            a.pop('concluida_quando', None)
        d['acoes'] = [a if x.get('id') == aid else x for x in d['acoes']]
        gravar(d)
        aud(u, 'status', 'acao:%s:%s' % (aid, s), antes, s)
        return jsonify(a)

    @app.route('/api/acoes/<aid>/encaminhar', methods=['POST'])
    def reu_acao_encaminha(aid):
        """Cria só o VÍNCULO com a próxima reunião. A ação é uma só."""
        u, err = exigir()
        if err:
            return err
        d = carregar()
        c = request.get_json(silent=True) or {}
        a = acha_acao(d, aid)
        if not a:
            return erro('ação não encontrada', 404)
        if not emp_ok(u, a.get('empresa')):
            return erro('esta ação não é da sua empresa', 403)
        if a.get('status') == 'concluida':
            return erro('ação concluída não vai como pendência para outra reunião')

        # A reunião de destino é ESCOLHIDA, e só entre as JÁ LANÇADAS
        # (realizada ou com a ata finalizada). Antes o sistema pegava sozinho
        # a próxima reunião agendada — a escolha é do gestor.
        def lancada(r):
            return (r.get('status') == 'realizada'
                    or (r.get('ata') or {}).get('status') == 'finalizada')

        candidatas = [r for r in d['reunioes']
                      if r.get('empresa') == a.get('empresa')
                      and r.get('area') == a.get('area')
                      and lancada(r)
                      and r.get('id') != a.get('reuniao_origem')]
        candidatas.sort(key=lambda x: (x.get('data') or '', x.get('inicio') or ''))

        destino = str(c.get('destino') or '').strip()
        if not destino:
            return jsonify({
                'escolher': True,
                'erro': 'Escolha para qual reunião já lançada esta ação vai.',
                'candidatas': [{'id': r['id'], 'data': r.get('data'),
                                'inicio': r.get('inicio'), 'responsavel': r.get('responsavel')}
                               for r in candidatas]}), 400
        prox = [r for r in candidatas if r.get('id') == destino]
        if not prox:
            return jsonify({
                'sem_reuniao': True,
                'erro': 'A reunião escolhida não está lançada para esta empresa e área. '
                        'Marque a reunião como realizada (ou finalize a ata) para poder '
                        'encaminhar ações para ela.',
                'candidatas': [{'id': r['id'], 'data': r.get('data'),
                                'inicio': r.get('inicio')} for r in candidatas]}), 409
        prox = prox[0]
        ja = any(x.get('reuniao_id') == prox['id'] for x in (a.get('acompanhamentos') or []))
        if not ja:
            a.setdefault('acompanhamentos', []).append(
                {'reuniao_id': prox['id'], 'quando': agora(), 'por': u.get('nome')})
        d['acoes'] = [a if x.get('id') == aid else x for x in d['acoes']]
        gravar(d)
        aud(u, 'encaminhar', 'acao:' + aid, None, {'para': prox['id']})
        return jsonify({'acao': a, 'reuniao': prox, 'ja': ja})

    # ------------------------------------------------------- histórico
    @app.route('/api/reuniao/historico', methods=['GET'])
    def reu_hist():
        u, err = exigir()
        if err:
            return err
        d = carregar()
        rs = [r for r in d['reunioes'] if emp_ok(u, r.get('empresa'))]
        rs = [r for r in rs if r.get('status') in ('realizada', 'cancelada')
              or (r.get('ata') or {}).get('status') == 'finalizada']
        rs.sort(key=lambda x: (x.get('data') or '', x.get('inicio') or ''), reverse=True)
        for r in rs:
            acoes = [a for a in d['acoes']
                     if a.get('reuniao_origem') == r['id']
                     or any(x.get('reuniao_id') == r['id'] for x in (a.get('acompanhamentos') or []))]
            r['_acoes'] = len(acoes)
            r['_pend'] = len([a for a in acoes if a.get('status') != 'concluida'])
        return jsonify({'reunioes': rs})

    return {'ARQ': ARQ, 'carregar': carregar}
