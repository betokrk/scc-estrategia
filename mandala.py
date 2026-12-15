"""
SCC Estratégia — Mandala Estratégica 2027.

A mandala é o início do planejamento. Estrutura:

  Mandala (por empresa)
    └─ Quadrante (1 Crescer · 2 Excelência · 3 Marca/Audiência · 4 Pessoas)
         └─ Objetivo estratégico (1.1, 1.2, 2.1 …)
              ├─ FCS (Fator Crítico de Sucesso)
              │    ├─ Plano de ação
              │    └─ Indicadores vinculados
              └─ andamento (meta atingida / falta preencher / sem dado)

Regras:
  - as 4 rádios compartilham a MESMA mandala (plano SCC);
    cada uma tem FCS, plano de ação e indicadores próprios;
  - a DITEC tem mandala própria;
  - nada existe solto: indicador criado no cadastro é vinculado a um FCS.
"""
import os
import re
import json
import uuid

from flask import request, jsonify


# ---------------------------------------------------------------- mapa
# Ligação entre o objetivo da mandala e o objetivo do cadastro (Scopi).
# É o que permite puxar os indicadores sozinho, sem ligar um por um.
MAPA_OBJETIVO = {
    # Cada objetivo do CADASTRO pertence a UM objetivo da mandala (o dono).
    # Antes dois objetivos da mandala puxavam o mesmo objetivo do cadastro e o
    # indicador era contado duas vezes (1.1 com 42 e o setor com 122).
    # Ordem de leitura: Mandala SCC -> Rádios -> DITEC.
    'scc-11': ['AUMENTAR FATURAMENTO'],
    'scc-12': ['TECNOLOGIA E SOLUÇÕES INOVADORAS'],
    'scc-13': ['ENTREGAS DE QUALIDADE'],
    'scc-21': ['MELHORAR A EFICIÊNCIA POR MEIO DA INTEGRAÇÃO DE SISTEMAS, PROCESSOS E PESSOAS'],
    'scc-22': ['RENTABILIDADE', 'EBITDA'],
    'scc-31': ['SUSTENTABILIDADE DO NEGÓCIO'],
    'scc-32': [],
    'scc-33': [],
    'scc-41': ['DESENVOLVIMENTO DE COMPETENCIAS'],
    'scc-42': [],
    'scc-43': ['ATRAIR E RETER TALENTOS'],
    'scc-44': [],
    # Mandala RÁDIOS (os mesmos objetivos do cadastro, por empresa)
    'radios-11': ['AUMENTAR FATURAMENTO'],
    'radios-12': ['TECNOLOGIA E SOLUÇÕES INOVADORAS'],
    'radios-21': ['MELHORAR A EFICIÊNCIA POR MEIO DA INTEGRAÇÃO DE SISTEMAS, PROCESSOS E PESSOAS'],
    'radios-22': ['RENTABILIDADE', 'EBITDA'],
    'radios-31': ['ENTREGAS DE QUALIDADE'],
    'radios-32': ['SUSTENTABILIDADE DO NEGÓCIO'],
    'radios-41': ['DESENVOLVIMENTO DE COMPETENCIAS'],
    'radios-42': ['ATRAIR E RETER TALENTOS'],
    # Mandala DITEC
    'ditec-11': ['AUMENTAR FATURAMENTO'],
    'ditec-12': ['ENTREGAS DE QUALIDADE'],
    'ditec-13': ['RENTABILIDADE', 'EBITDA'],
    'ditec-14': ['TECNOLOGIA E SOLUÇÕES INOVADORAS'],
    'ditec-21': ['MELHORAR A EFICIÊNCIA POR MEIO DA INTEGRAÇÃO DE SISTEMAS, PROCESSOS E PESSOAS'],
    'ditec-31': ['SUSTENTABILIDADE DO NEGÓCIO'],
    'ditec-32': [],
    'ditec-41': [],
    'ditec-42': ['DESENVOLVIMENTO DE COMPETENCIAS'],
    'ditec-43': ['ATRAIR E RETER TALENTOS'],
}


# Pilar (perspectiva do BSC) de cada objetivo da mandala.
PILAR_OBJETIVO = {
    'scc-11': 'fin', 'scc-12': 'mer', 'scc-13': 'mer',
    'scc-21': 'pro', 'scc-22': 'pro',
    'scc-31': 'mer', 'scc-32': 'pro', 'scc-33': 'mer',
    'scc-41': 'pes', 'scc-42': 'pes', 'scc-43': 'pes', 'scc-44': 'pes',
    'ditec-11': 'mer', 'ditec-12': 'mer', 'ditec-13': 'fin', 'ditec-14': 'pro',
    'ditec-21': 'pro',
    'ditec-31': 'mer', 'ditec-32': 'mer',
    'ditec-41': 'pes', 'ditec-42': 'pes', 'ditec-43': 'pes',
    'radios-11': 'fin', 'radios-12': 'fin',
    'radios-21': 'pro', 'radios-22': 'pro',
    'radios-31': 'mer', 'radios-32': 'mer',
    'radios-41': 'pes', 'radios-42': 'pes',
}


# Pilar (perspectiva do BSC) de cada objetivo da mandala.
PILAR_OBJETIVO = {
    'scc-11': 'fin', 'scc-12': 'mer',
    'scc-21': 'pro', 'scc-22': 'pro',
    'scc-31': 'mer', 'scc-32': 'mer',
    'scc-41': 'pes', 'scc-42': 'pes',
    'ditec-11': 'mer', 'ditec-12': 'mer', 'ditec-13': 'fin', 'ditec-14': 'pro',
    'ditec-21': 'pro',
    'ditec-31': 'mer', 'ditec-32': 'mer',
    'ditec-41': 'pes', 'ditec-42': 'pes', 'ditec-43': 'pes',
    'radios-11': 'fin', 'radios-12': 'fin',
    'radios-21': 'pro', 'radios-22': 'pro',
    'radios-31': 'mer', 'radios-32': 'mer',
    'radios-41': 'pes', 'radios-42': 'pes',
}

# ---------------------------------------------------------------- mandalas

# As empresas que são a MESMA unidade contábil aparecem com duas siglas na
# base (a rádio e a sua repetidora). A mandala declarava só a sigla "dona"
# (RMS/RGL) e a outra (RAL/RUL) ficava sem mandala — caía no SCC Serra.
PAR_EMPRESA = {'RUL': 'RGL', 'RGL': 'RUL', 'RAL': 'RMS', 'RMS': 'RAL'}


def com_par(empresas):
    """A lista de empresas mais o par de cada uma."""
    fora = set(empresas or [])
    for e in list(fora):
        p_ = PAR_EMPRESA.get(e)
        if p_:
            fora.add(p_)
    return fora

# cores oficiais medidas nas imagens
VERDE='#1C904F'; ROXO='#6E3FBF'; AZUL='#1D81CF'; LARANJA='#E5921C'
VALORES=['Família','Credibilidade','Empreendedorismo','Responsabilidade social e ambiental',
         'Comprometimento','Ética','Excelência','Pessoas','Entender para atender']

MANDALA_SCC = {
    'id': 'scc', 'versao_estrutura': '2027-3', 'nome': 'Mandala SCC Serra',
    'empresas': ['RCL', 'RMS', 'RGL', 'RNL'],
    'subtitulo': 'Diretrizes da Holding SCC alinhadas à Mandala Estratégica',
    'centro': ['RESULTADO', 'CLIENTE', 'VALOR'],
    'missao': 'Encantar famílias e organizações com mídia de credibilidade, desenvolvendo '
              'conteúdo e negócios inovadores, contribuindo para uma sociedade melhor.',
    'visao': 'Ser o principal ecossistema de comunicação da Serra Catarinense e referência '
             'em tecnologia para missão crítica.',
    'valores': VALORES,
    'orgaos': ['CORPORATE', 'TECNOLOGIA', 'NOVOS NEGÓCIOS', 'GESTÃO INTEGRADA'],
    'quadrantes': [
        {'num': 1, 'nome': 'Crescer com Sustentabilidade, Inovação e Rentabilidade',
         'curto': 'Crescer com Sustentabilidade, Inovação e Rentabilidade',
         'cor': VERDE, 'objetivos': [
            {'num': '1.1', 'nome': 'Expandir negócios e fontes de receita.'},
            {'num': '1.2', 'nome': 'Desenvolver novos produtos, serviços e soluções.'},
            {'num': '1.3', 'nome': 'Identificar e aproveitar novas oportunidades de mercado.'},
        ]},
        {'num': 2, 'nome': 'Excelência na Gestão', 'curto': 'Excelência na Gestão',
         'cor': ROXO, 'objetivos': [
            {'num': '2.1', 'nome': 'Otimizar processos e recursos de forma sustentável no médio e longo prazo.'},
            {'num': '2.2', 'nome': 'Fortalecer a gestão orientada a resultados.'},
        ]},
        {'num': 3, 'nome': 'Aumentar o Número de Utilizadores dos Produtos Novos e Atuais',
         'curto': 'Aumentar o Número de Utilizadores dos Produtos Novos e Atuais',
         'cor': AZUL, 'objetivos': [
            {'num': '3.1', 'nome': 'Aumentar o número de utilizadores seja com audiência nas nossas plataformas ou usuários dos nossos serviços.'},
            {'num': '3.2', 'nome': 'Criar e desenvolver novos produtos e serviços.'},
            {'num': '3.3', 'nome': 'Entregar produtos com credibilidade, rentabilidade e relevância.'},
        ]},
        {'num': 4, 'nome': 'Atrair, Desenvolver e Cuidar das Pessoas e Sociedade',
         'curto': 'Atrair, Desenvolver e Cuidar das Pessoas e Sociedade',
         'cor': LARANJA, 'objetivos': [
            {'num': '4.1', 'nome': 'Desenvolver competências e promover a cultura.'},
            {'num': '4.2', 'nome': 'Fortalecer a cultura de excelência e engajamento dos times.'},
            {'num': '4.3', 'nome': 'Fortalecer práticas de desenvolvimento e retenção de talentos.'},
            {'num': '4.4', 'nome': 'Promover um ambiente de colaboração e desenvolvimento contínuo.'},
        ]},
    ],
}

MANDALA_RADIOS = {
    'id': 'radios', 'versao_estrutura': '2027-3', 'nome': 'Mandala Rádios',
    'empresas': ['RCL', 'RMS', 'RGL', 'RNL'],
    'subtitulo': 'Diretrizes do SCC Serra alinhadas à Mandala Estratégica',
    'centro': ['RESULTADO', 'CLIENTE', 'VALOR'],
    'missao': 'Informar com responsabilidade e credibilidade, gerar entretenimento, conexão '
              'na sociedade onde atua e resultado ao cliente anunciante.',
    'visao': 'Ser o maior e melhor ecossistema de comunicação da Serra Catarinense e '
             'referência entre os ecossistemas regionais do Brasil.',
    'valores': VALORES,
    'quadrantes': [
        {'num': 1, 'nome': 'Crescer em Vendas e Faturamento com Sustentabilidade',
         'curto': 'Crescer em Vendas e Faturamento com Sustentabilidade',
         'foco': '★ FOCO  Crescimento · Vendas · Faturamento · Rentabilidade',
         'cor': VERDE, 'objetivos': [
            {'num': '1.1', 'nome': 'Crescer o faturamento anual em relação ao ano anterior.'},
            {'num': '1.2', 'nome': 'Desenvolver novas oportunidades de crescimento com rentabilidade do SCC SERRA.'},
        ]},
        {'num': 2, 'nome': 'Excelência na Gestão', 'curto': 'Excelência na Gestão',
         'foco': '★ FOCO  Eficiência · Processos · Custos · Gestão · Resultados',
         'cor': ROXO, 'objetivos': [
            {'num': '2.1', 'nome': 'Otimizar processos e recursos de forma sustentável a médio e longo prazo.'},
            {'num': '2.2', 'nome': 'Fortalecer a gestão por metas e indicadores com foco em eficiência e rentabilidade do SCC SERRA.'},
        ]},
        {'num': 3, 'nome': 'Fortalecer a Marca e a Audiência com Credibilidade',
         'curto': 'Fortalecer a Marca e a Audiência com Credibilidade',
         'foco': '★ FOCO  Audiência · Credibilidade · Conteúdo · Marca · Alcance · Engajamento',
         'cor': AZUL, 'objetivos': [
            {'num': '3.1', 'nome': 'Produzir conteúdo relevante e de qualidade fortalecendo a credibilidade e a confiança.'},
            {'num': '3.2', 'nome': 'Ampliar a audiência e o engajamento multiplataforma.'},
        ]},
        {'num': 4, 'nome': 'Atrair, Desenvolver e Cuidar das Pessoas e Sociedade',
         'curto': 'Atrair, Desenvolver e Cuidar das Pessoas e Sociedade',
         'foco': '★ FOCO  Pessoas · Desenvolvimento · Capacitação · Cultura · Engajamento · Talentos',
         'cor': LARANJA, 'objetivos': [
            {'num': '4.1', 'nome': 'Fortalecer políticas de atração, desenvolvimento de competências e retenção de talentos.'},
            {'num': '4.2', 'nome': 'Fortalecer a cultura de excelência e o engajamento das equipes.'},
        ]},
    ],
}

MANDALA_DITEC = {
    'id': 'ditec', 'versao_estrutura': '2027-3', 'nome': 'Mandala DITEC',
    'empresas': ['DTL'],
    'subtitulo': 'Diretrizes da DITEC alinhadas à Mandala Estratégica',
    'centro': ['RESULTADO', 'CLIENTE', 'VALOR'],
    'missao': 'Oferecer soluções tecnológicas confiáveis e acessíveis em comunicação, '
              'garantindo segurança, proteção e integração para pessoas e organizações, '
              'com inovação e credibilidade.',
    'visao': 'Ser a melhor empresa em soluções de comunicação crítica de voz e imagens na '
             'região sul do Brasil, expandindo nossos negócios com sustentabilidade, '
             'inovação e rentabilidade.',
    'valores': VALORES,
    'quadrantes': [
        {'num': 1, 'nome': 'Crescer com Sustentabilidade', 'curto': 'Crescer com Sustentabilidade',
         'cor': VERDE, 'objetivos': [
            {'num': '1.1', 'nome': 'Posicionamento de marca e MKT.'},
            {'num': '1.2', 'nome': 'Nosso cliente deve perceber valor agregado e qualidade dos nossos produtos e soluções.'},
            {'num': '1.3', 'nome': 'Ter portfólio competitivo com produto escalável e rentável.'},
            {'num': '1.4', 'nome': 'Desenvolver (manter) soluções integradas e inovadoras.'},
        ]},
        {'num': 2, 'nome': 'Excelência na Gestão', 'curto': 'Excelência na Gestão',
         'cor': ROXO, 'objetivos': [
            {'num': '2.1', 'nome': 'Impulsionar a excelência da gestão por meio da inovação e iniciativas de melhoria dos processos.'},
        ]},
        {'num': 3, 'nome': 'Fidelizar e Expandir com Credibilidade e Rentabilidade',
         'curto': 'Fidelizar e Expandir com Credibilidade e Rentabilidade',
         'cor': AZUL, 'objetivos': [
            {'num': '3.1', 'nome': 'Ter estratégias para fidelização dos clientes atuais.'},
            {'num': '3.2', 'nome': 'Ter estratégias de atração de novos clientes.'},
        ]},
        {'num': 4, 'nome': 'Atrair, Desenvolver e Cuidar das Pessoas e Sociedade',
         'curto': 'Atrair, Desenvolver e Cuidar das Pessoas e Sociedade',
         'cor': LARANJA, 'objetivos': [
            {'num': '4.1', 'nome': 'Manter e ampliar as iniciativas de sustentabilidade e responsabilidade social.'},
            {'num': '4.2', 'nome': 'Focar no desenvolvimento de competências, engajamento e retenção de talentos.'},
            {'num': '4.3', 'nome': 'Fortalecer cultura, pertencimento e comunicação interna.'},
        ]},
    ],
}


def ligar(app, ctx):
    ler_json = ctx['ler_json']
    gravar_json = ctx['gravar_json']
    agora = ctx['agora']
    exigir = ctx['exigir']
    PASTA = ctx['PASTA']

    ARQ = os.path.join(PASTA, 'mandala.json')

    # cor canônica de cada quadrante (conforme o documento 2027)
    CORES = {}
    for _m in (MANDALA_SCC, MANDALA_DITEC):
        for _q in _m['quadrantes']:
            CORES[(_m['id'], str(_q['num']))] = _q['cor']

    def carregar():
        d = ler_json(ARQ, None)
        if not isinstance(d, dict) or 'mandalas' not in d:
            d = semear()
        semente = semear_base()
        if migrar(d, semente):
            gravar(d)
        # corrige a cor de quem foi semeado antes do ajuste (produção)
        mudou = False
        for m in d.get('mandalas') or []:
            for q in m.get('quadrantes') or []:
                certa = CORES.get((m['id'], str(q.get('num'))))
                if certa and q.get('cor') != certa:
                    q['cor'] = certa
                    mudou = True
        if mudou:
            gravar(d)
        return d

    def gravar(d):
        d['_atualizado'] = agora()
        gravar_json(ARQ, d)


    def semear_base():
        """As mandalas como estão definidas no código (sem tocar no arquivo)."""
        def prep(m):
            m = json.loads(json.dumps(m))
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    o['id'] = m['id'] + '-' + o['num'].replace('.', '')
                    for i, f in enumerate(o.get('fcs') or []):
                        f['id'] = o['id'] + '-f' + str(i + 1)
                        f.setdefault('acoes', [])
                        f.setdefault('indicadores', [])
                        f.setdefault('por_empresa', {})
            return m
        return {'mandalas': [prep(MANDALA_SCC), prep(MANDALA_RADIOS), prep(MANDALA_DITEC)]}

    def migrar(d, semente):
        """Alinha a estrutura ao documento novo SEM perder o que foi feito:
        mantém os FCAs (ações, indicadores, planos por rádio) de cada objetivo
        cujo id continua existindo, e completa o que falta. Objetivo que sumiu
        do documento tem o conteúdo guardado em 'objetivos_antigos'."""
        mudou = False
        antigos = d.setdefault('objetivos_antigos', {})
        for sm in semente['mandalas']:
            alvo = [m for m in d['mandalas'] if m['id'] == sm['id']]
            if not alvo:
                d['mandalas'].append(sm)
                mudou = True
                continue
            m = alvo[0]
            # a estrutura vem do documento na PRIMEIRA vez (versao_estrutura);
            # depois disso o texto é do cliente e NÃO se sobrescreve
            primeira = m.get('versao_estrutura') != sm.get('versao_estrutura')
            if primeira:
                for k in ('nome', 'subtitulo', 'missao', 'visao', 'valores', 'empresas'):
                    if k in sm and m.get(k) != sm[k]:
                        m[k] = sm[k]
                        mudou = True
            if m.get('versao_estrutura') != sm.get('versao_estrutura'):
                m['versao_estrutura'] = sm.get('versao_estrutura')
                mudou = True
            # FCS que já existiam, por id de objetivo
            antigos_fcs = {}
            for q in m.get('quadrantes') or []:
                for o in q.get('objetivos') or []:
                    fcs = o.get('fcs') or []
                    if fcs:
                        antigos_fcs[o['id']] = fcs
                    else:
                        antigos_fcs.setdefault(o['id'], [])
            # quadrantes e objetivos: SO na primeira vez de cada estrutura.
            # Depois disso o texto e do cliente (nome do quadrante, titulo e
            # numero do objetivo) e sobrescrever apagaria a edicao dele.
            if not primeira:
                for sq in sm['quadrantes']:
                    for q in m.get('quadrantes') or []:
                        if str(q.get('num')) == str(sq.get('num')) and q.get('cor') != sq.get('cor'):
                            q['cor'] = sq.get('cor')
                            mudou = True
                continue
            novos_q = []
            for sq in sm['quadrantes']:
                nq = json.loads(json.dumps(sq))
                for o in nq['objetivos']:
                    velhos = antigos_fcs.get(o['id'])
                    if velhos:
                        # preserva exatamente o que o cliente já escreveu
                        # (mesmo que o número de FCS seja outro, mantém os dois lados)
                        nomes_novos = [x['nome'] for x in o.get('fcs') or []]
                        usados = []
                        fcs_final = []
                        for nome in nomes_novos:
                            achado = next((v for v in velhos
                                           if v.get('nome') == nome and v not in usados), None)
                            if achado:
                                usados.append(achado)
                                fcs_final.append(achado)
                            else:
                                base = next((x for x in o['fcs'] if x['nome'] == nome), {})
                                base = json.loads(json.dumps(base))
                                base.setdefault('acoes', [])
                                base.setdefault('indicadores', [])
                                base.setdefault('por_empresa', {})
                                fcs_final.append(base)
                        # FCS que o cliente criou e não existem no documento: mantém
                        for v in velhos:
                            if v not in usados and v.get('nome'):
                                fcs_final.append(v)
                        for i, f in enumerate(fcs_final):
                            f.setdefault('acoes', [])
                            f.setdefault('indicadores', [])
                            f.setdefault('por_empresa', {})
                        o['fcs'] = fcs_final
                novos_q.append(nq)
            if m.get('quadrantes') != novos_q:
                m['quadrantes'] = novos_q
                mudou = True
            # objetivos que saíram do documento ficam guardados
            ids_novos = set()
            for q in sm['quadrantes']:
                for o in q['objetivos']:
                    ids_novos.add(o['id'])
            for oid, fcs in antigos_fcs.items():
                if oid not in ids_novos and fcs:
                    antigos[oid] = fcs
                    mudou = True
        # garante que todas as mandalas do código existam
        for sm in semente['mandalas']:
            if not any(m['id'] == sm['id'] for m in d['mandalas']):
                d['mandalas'].append(sm)
                mudou = True
        return mudou

    def semear():
        """Cria as três mandalas com FCS e ids estáveis."""
        def prep(m):
            m = json.loads(json.dumps(m))
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    o['id'] = m['id'] + '-' + o['num'].replace('.', '')
                    for i, f in enumerate(o.get('fcs') or []):
                        f['id'] = o['id'] + '-f' + str(i + 1)
                        f.setdefault('acoes', [])
                        f.setdefault('indicadores', [])   # plano da mandala (grupo)
                        f.setdefault('responsavel', '')
                        f.setdefault('prazo', '')
                        # POR EMPRESA: a mandala é uma; o plano e os indicadores
                        # de cada rádio são dela. Fica em f['por_empresa'][sigla].
                        f.setdefault('por_empresa', {})
            return m
        d = {'mandalas': [prep(MANDALA_SCC), prep(MANDALA_RADIOS), prep(MANDALA_DITEC)],
             'criado': agora()}
        for m in d['mandalas']:
            m['versao_estrutura'] = m.get('versao_estrutura') or '2027-1'
        gravar(d)
        return d

    def erro(msg, cod=400):
        return jsonify({'erro': msg}), cod

    def bloco(f, emp):
        """O plano daquele FCS NAQUELA empresa (rádio)."""
        pe = f.setdefault('por_empresa', {})
        b = pe.setdefault(emp, {'indicadores': [], 'acoes': []})
        b.setdefault('indicadores', [])
        b.setdefault('acoes', [])
        return b

    def pode(u):
        return u.get('nivel') in ('admin', 'gestor')

    # ------------------------------------------------------------ GET
    @app.route('/api/mandala', methods=['GET'])
    def mandala_get():
        u, err = exigir()
        if err:
            return err
        d = carregar()
        minhas = set(u.get('emp') or [])
        # recorte: uma empresa (rádio) ou todas
        recorte = str(request.args.get('empresa') or '').strip()

        # catálogo de indicadores (cadastro), já filtrado pela permissão
        cad = ler_json(os.path.join(PASTA, 'cadastros.json'), {}) or {}
        todos = cad.get('indicadores') or []
        catalogo = {}
        for i in todos:
            if i.get('ativo') == 0:
                continue
            if i.get('empresa') not in minhas:
                continue
            catalogo[str(i.get('id'))] = {
                'cod': str(i.get('id')), 'nome': i.get('nome'),
                'empresa': i.get('empresa'), 'objetivo': i.get('objetivo'),
                'unidade': i.get('unidade'), 'direcao': i.get('direcao')
            }

        pilares = {p['id']: p for p in (cad.get('pilares') or [])}

        visiveis = []
        for m in d['mandalas']:
            if not (minhas & set(m.get('empresas') or [])):
                continue
            mm = json.loads(json.dumps(m))
            for q in mm['quadrantes']:
                for o in q['objetivos']:
                    pid = o.get('pilar') or PILAR_OBJETIVO.get(o['id'], '')
                    o['pilar'] = pid
                    pl = pilares.get(pid) or {}
                    o['pilar_nome'] = pl.get('nome', '')
                    o['pilar_cor'] = pl.get('cor', '#6b7c72')
                    # sugere os indicadores do cadastro ligados a este objetivo
                    alvos = MAPA_OBJETIVO.get(o['id'], [])
                    sug = [c for c in catalogo.values() if c['objetivo'] in alvos
                           and c['empresa'] in (mm.get('empresas') or [])]
                    o['sugeridos'] = sug[:40]
                    # a tela vê um campo só: manual + automático
                    for f in (o.get('fcs') or []):
                        manuais = [str(x) for x in (f.get('indicadores') or [])]
                        # 'auto' não entra mais: ele guardava a ligação por
                        # objetivo do cadastro e fazia o mesmo indicador
                        # aparecer em vários objetivos (107 onde há 81).
                        f['efetivos'] = list(manuais)
                        # plano por empresa: cada rádio tem o seu
                        pe = f.get('por_empresa') or {}
                        for sig, b in pe.items():
                            b['indicadores'] = [str(x) for x in (b.get('indicadores') or [])]
                        f['empresas_plano'] = list(pe.keys())
            visiveis.append(mm)

        return jsonify({'mandalas': visiveis, 'por_empresa': por_empresa(d),
                        'recorte': recorte,
                        'catalogo': {k: v for k, v in catalogo.items()},
                        'pilares': [{'id': p['id'], 'nome': p['nome'], 'cor': p.get('cor')}
                                    for p in (cad.get('pilares') or []) if p.get('ativo') != 0]})

    def por_empresa(d):
        """Qual mandala cada empresa usa (as 4 rádios usam a mesma).

        O par entra junto: Araucária (RAL) usa a mesma mandala do Massa
        (RMS), e Urubici (RUL) a mesma da Gralha (RGL)."""
        mapa = {}
        for m in d['mandalas']:
            for e in com_par(m.get('empresas')):
                mapa[e] = m['id']
        return mapa

    # ------------------------------------------------------------ FCS
    @app.route('/api/mandala/<mid>/fcs', methods=['POST'])
    def fcs_cria(mid):
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        c = request.get_json(silent=True) or {}
        obj_id = str(c.get('objetivo') or '')
        nome = str(c.get('nome') or '').strip()
        if len(nome) < 2:
            return erro('informe o nome do fator crítico')
        d = carregar()
        achou = None
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    if o['id'] == obj_id:
                        achou = o
        if not achou:
            return erro('objetivo não encontrado', 404)
        novo = {'id': obj_id + '-f' + uuid.uuid4().hex[:4], 'nome': nome,
                'meta': str(c.get('meta') or ''), 'acoes': [],
                'indicadores': list(c.get('indicadores') or []),
                'responsavel': str(c.get('responsavel') or ''),
                'prazo': str(c.get('prazo') or '')}
        achou.setdefault('fcs', []).append(novo)
        gravar(d)
        return jsonify(novo), 201

    @app.route('/api/mandala/<mid>/fcs/<fid>', methods=['PUT'])
    def fcs_edita(mid, fid):
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        c = request.get_json(silent=True) or {}
        d = carregar()
        alvo = None
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    for f in o.get('fcs') or []:
                        if f['id'] == fid:
                            alvo = f
        if not alvo:
            return erro('fator não encontrado', 404)
        for k in ('nome', 'meta', 'responsavel', 'prazo'):
            if k in c:
                alvo[k] = str(c.get(k) or '')
        if 'indicadores' in c and isinstance(c['indicadores'], list):
            alvo['indicadores'] = [str(x) for x in c['indicadores']]
        gravar(d)
        return jsonify(alvo)

    @app.route('/api/mandala/<mid>/fcs/<fid>/acao', methods=['POST'])
    def acao_cria(mid, fid):
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        c = request.get_json(silent=True) or {}
        nome = str(c.get('nome') or '').strip()
        if len(nome) < 2:
            return erro('informe a ação')
        d = carregar()
        alvo = None
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    for f in o.get('fcs') or []:
                        if f['id'] == fid:
                            alvo = f
        if not alvo:
            return erro('fator não encontrado', 404)
        a = {'id': 'a' + uuid.uuid4().hex[:6], 'nome': nome,
             'responsavel': str(c.get('responsavel') or ''),
             'prazo': str(c.get('prazo') or ''),
             'status': str(c.get('status') or 'nao_iniciado'),
             'progresso': int(c.get('progresso') or 0),
             'criado': agora()}
        alvo.setdefault('acoes', []).append(a)
        gravar(d)
        return jsonify(a), 201

    @app.route('/api/mandala/<mid>/fcs/<fid>/acao/<aid>', methods=['PUT'])
    def acao_edita(mid, fid, aid):
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar', 403)
        c = request.get_json(silent=True) or {}
        d = carregar()
        alvo = None
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    for f in o.get('fcs') or []:
                        for a in f.get('acoes') or []:
                            if a['id'] == aid:
                                alvo = a
        if not alvo:
            return erro('ação não encontrada', 404)
        for k in ('nome', 'responsavel', 'prazo', 'status'):
            if k in c:
                alvo[k] = str(c.get(k) or '')
        if 'progresso' in c:
            alvo['progresso'] = max(0, min(100, int(c.get('progresso') or 0)))
        if alvo.get('progresso', 0) >= 100:
            alvo['status'] = 'concluido'
        alvo['atualizado'] = agora()
        gravar(d)
        return jsonify(alvo)

    @app.route('/api/mandala/<mid>/fcs/<fid>', methods=['DELETE'])
    def fcs_apaga(mid, fid):
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração apaga um fator', 403)
        d = carregar()
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    o['fcs'] = [f for f in (o.get('fcs') or []) if f['id'] != fid]
        gravar(d)
        return jsonify({'ok': True})

    # ------------------------------------------------------------ vínculo
    @app.route('/api/mandala/<mid>/fcs/<fid>/vincular', methods=['POST'])
    def vincular(mid, fid):
        """Liga (ou desliga) um indicador do cadastro a este FCS."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar', 403)
        c = request.get_json(silent=True) or {}
        cod = str(c.get('indicador') or '')
        ligar_ = bool(c.get('ligar', True))
        d = carregar()
        alvo = None
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    for f in o.get('fcs') or []:
                        if f['id'] == fid:
                            alvo = f
        if not alvo:
            return erro('fator não encontrado', 404)
        lista = [str(x) for x in (alvo.get('indicadores') or [])]
        if ligar_ and cod not in lista:
            lista.append(cod)
        if not ligar_ and cod in lista:
            lista = [x for x in lista if x != cod]
        alvo['indicadores'] = lista
        gravar(d)
        return jsonify(alvo)


    @app.route('/api/mandala/<mid>/auto', methods=['POST'])
    def auto_vincular(mid):
        """Liga ao objetivo todos os indicadores sugeridos do objetivo.
        Resolve o trabalho de ligar 194 indicadores um por um."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        c = request.get_json(silent=True) or {}
        obj_id = str(c.get('objetivo') or '')
        d = carregar()
        cad = ler_json(os.path.join(PASTA, 'cadastros.json'), {}) or {}
        # só as empresas da PRÓPRIA mandala (a DITEC não pega indicador de rádio)
        alvo_m = [x for x in d['mandalas'] if x['id'] == mid]
        empresas_m = set((alvo_m[0].get('empresas') if alvo_m else []) or [])
        permitidas = empresas_m & set(u.get('emp') or [])
        if u.get('nivel') == 'admin' and not permitidas:
            permitidas = empresas_m
        todos = [i for i in (cad.get('indicadores') or [])
                 if i.get('ativo') != 0 and i.get('empresa') in permitidas]
        alvos = MAPA_OBJETIVO.get(obj_id, [])
        achados = [str(i.get('id')) for i in todos if i.get('objetivo') in alvos]
        ligados = 0
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    if o['id'] != obj_id:
                        continue
                    fcs = o.get('fcs') or []
                    if not fcs:
                        continue
                    # distribui entre os FCS do objetivo, em rodízio.
                    # Guardo em 'auto' — o que o usuário marcou fica em 'indicadores'
                    # e nunca é apagado por uma religação.
                    for n, f in enumerate(fcs):
                        f['auto'] = []
                    for n, f in enumerate(fcs):
                        pedaco = [c for c in achados[n::len(fcs)]]
                        f['auto'] = pedaco
                        ligados += len(pedaco)
        gravar(d)
        return jsonify({'ok': True, 'vinculados': len(achados), 'objetivo': obj_id})


    @app.route('/api/mandala/<mid>/limpar', methods=['POST'])
    def limpar_auto(mid):
        """Apaga só os vínculos automáticos. O que foi marcado à mão fica."""
        u, err = exigir()
        if err:
            return err
        if u.get('nivel') != 'admin':
            return erro('só a administração limpa', 403)
        d = carregar()
        n = 0
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    for f in o.get('fcs') or []:
                        n += len(f.get('auto') or [])
                        f['auto'] = []
        gravar(d)
        return jsonify({'ok': True, 'removidos': n})


    @app.route('/api/mandala/<mid>/fcs/<fid>/empresa/<emp>', methods=['POST'], endpoint='plano_empresa')
    def plano_empresa(mid, fid, emp):
        """Grava o plano daquele FCS NAQUELA empresa (rádio).
        A mandala é uma; o plano de ação e os indicadores são de cada rádio."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        if emp not in (u.get('emp') or []) and u.get('nivel') != 'admin':
            return erro('esta empresa não é do seu acesso', 403)
        c = request.get_json(silent=True) or {}
        d = carregar()
        alvo = None
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            if emp not in (m.get('empresas') or []):
                return erro('esta empresa não usa esta mandala', 400)
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    for f in o.get('fcs') or []:
                        if f['id'] == fid:
                            alvo = f
        if not alvo:
            return erro('fator não encontrado', 404)
        b = bloco(alvo, emp)
        if 'indicadores' in c and isinstance(c['indicadores'], list):
            b['indicadores'] = [str(x) for x in c['indicadores']]
        if 'meta' in c:
            b['meta'] = str(c.get('meta') or '')
        if 'responsavel' in c:
            b['responsavel'] = str(c.get('responsavel') or '')
        b['atualizado'] = agora()
        gravar(d)
        return jsonify({'empresa': emp, 'bloco': b})

    @app.route('/api/mandala/<mid>/fcs/<fid>/empresa/<emp>/acao', methods=['POST'], endpoint='acao_empresa')
    def acao_empresa(mid, fid, emp):
        """Plano de ação daquela rádio para aquele fator."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar', 403)
        if emp not in (u.get('emp') or []) and u.get('nivel') != 'admin':
            return erro('esta empresa não é do seu acesso', 403)
        c = request.get_json(silent=True) or {}
        nome = str(c.get('nome') or '').strip()
        if len(nome) < 2:
            return erro('informe a ação')
        d = carregar()
        alvo = None
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    for f in o.get('fcs') or []:
                        if f['id'] == fid:
                            alvo = f
        if not alvo:
            return erro('fator não encontrado', 404)
        b = bloco(alvo, emp)
        a = {'id': 'a' + uuid.uuid4().hex[:6], 'nome': nome,
             'responsavel': str(c.get('responsavel') or ''),
             'prazo': str(c.get('prazo') or ''),
             'status': str(c.get('status') or 'nao_iniciado'),
             'progresso': int(c.get('progresso') or 0),
             'empresa': emp, 'criado': agora()}
        b['acoes'].append(a)
        gravar(d)
        return jsonify(a), 201

    @app.route('/api/mandala/<mid>/fcs/<fid>/empresa/<emp>/plano', methods=['GET'], endpoint='ler_plano_empresa')
    def ler_plano_empresa(mid, fid, emp):
        u, err = exigir()
        if err:
            return err
        d = carregar()
        for m in d['mandalas']:
            if m['id'] != mid:
                continue
            for q in m['quadrantes']:
                for o in q['objetivos']:
                    for f in o.get('fcs') or []:
                        if f['id'] == fid:
                            b = (f.get('por_empresa') or {}).get(emp) or {'indicadores': [], 'acoes': []}
                            return jsonify({'fator': f['nome'], 'empresa': emp, 'plano': b})
        return erro('fator não encontrado', 404)



    @app.route('/api/mandala/<mid>/objetivo/<oid>', methods=['PUT'])
    def mandala_objetivo(mid, oid):
        """Edita o texto de um objetivo (título, número e pilar) sem código."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        c = request.get_json(silent=True) or {}
        d = carregar()
        m = next((x for x in d['mandalas'] if x['id'] == mid), None)
        if not m:
            return erro('mandala não encontrada', 404)
        achou = None
        for q in m['quadrantes']:
            for o in q['objetivos']:
                if o['id'] == oid:
                    achou = o
        if not achou:
            return erro('objetivo não encontrado', 404)
        for k in ('nome', 'num', 'pilar'):
            if k in c:
                achou[k] = str(c.get(k) or '').strip()
        gravar(d)
        return jsonify({'ok': True, 'objetivo': achou})

    @app.route('/api/mandala/<mid>/centro', methods=['PUT'])
    def mandala_centro(mid):
        """Edita as três palavras do centro (RESULTADO / CLIENTE / VALOR)."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        c = request.get_json(silent=True) or {}
        d = carregar()
        m = next((x for x in d['mandalas'] if x['id'] == mid), None)
        if not m:
            return erro('mandala não encontrada', 404)
        if isinstance(c.get('centro'), list):
            m['centro'] = [str(x) for x in c['centro']][:3]
        if 'orgaos' in c and isinstance(c.get('orgaos'), list):
            m['orgaos'] = [str(x) for x in c['orgaos']]
        gravar(d)
        return jsonify({'ok': True, 'mandala': m})


    @app.route('/api/mandala/<mid>/ligar-objetivos', methods=['POST'])
    def ligar_objetivos(mid):
        """Liga aos objetivos da mandala os indicadores que JÁ existem no
        cadastro, pelo mapa objetivo-da-mandala -> objetivo-do-cadastro.

        Não inventa nada: indicador que não tem objetivo correspondente
        fica de fora e é devolvido na resposta como 'sem par'."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        d = carregar()
        m = next((x for x in d['mandalas'] if x['id'] == mid), None)
        if not m:
            return erro('mandala não encontrada', 404)
        cad = ler_json(os.path.join(PASTA, 'cadastros.json'), {}) or {}
        todos = [i for i in (cad.get('indicadores') or []) if i.get('ativo') != 0]
        empresas_m = com_par(m.get('empresas'))
        corpo = request.get_json(silent=True)
        alvo = str((corpo if isinstance(corpo, dict) else {}).get('empresa') or '')
        if alvo:
            empresas_m = {alvo}
        ligados, sem_par = 0, []
        for q in m['quadrantes']:
            for o in q['objetivos']:
                # PRIMEIRO limpa: cada FCS do objetivo começa sem indicador.
                # Antes a limpeza ficava depois dos 'continue' e, quando o
                # objetivo não tinha par, os FCS antigos ficavam cheios e o
                # mesmo indicador era contado em 2, 2.1 e 3.2 ao mesmo tempo.
                # O plano de ação de cada FCS fica intacto.
                for f_ in (o.get('fcs') or []):
                    f_['indicadores'] = []
                    # 'auto' é a ligação antiga e a rota GET soma auto + manual
                    # em 'efetivos': era ela que voltava cheia a cada leitura.
                    f_['auto'] = []
                    # `efetivos` era o cache antigo e vence na leitura quando
                    # existe: sai de TODO FCS, inclusive dos que já estavam
                    # vazios (4.1 e 4.2 guardavam 2 cada um).
                    f_.pop('efetivos', None)
                    for b2 in (f_.get('por_empresa') or {}).values():
                        b2['indicadores'] = []
                        b2.pop('efetivos', None)
                nomes = MAPA_OBJETIVO.get(o['id']) or []
                if not nomes:
                    sem_par.append({'objetivo': o['num'], 'motivo': 'sem mapa para o cadastro'})
                    continue
                # POR EMPRESA: o mesmo nome de objetivo no cadastro é usado
                # por várias empresas ("AUMENTAR FATURAMENTO" existe na Ditec
                # e no Clube), então cada empresa recebe só os seus.
                por_emp = {}
                for i in todos:
                    if str(i.get('objetivo') or '').strip() not in nomes:
                        continue
                    emp = i.get('empresa')
                    if emp not in empresas_m:
                        continue
                    por_emp.setdefault(emp, []).append(str(i.get('id')))
                if not por_emp:
                    sem_par.append({'objetivo': o['num'], 'motivo': 'nenhum indicador do cadastro nesses objetivos'})
                    continue
                fcs = o.get('fcs') or []
                if not fcs:
                    fcs = [{'id': o['id'] + '-f1', 'nome': o['nome'][:80],
                            'acoes': [], 'indicadores': [], 'por_empresa': {}}]
                f = fcs[0]
                f.setdefault('acoes', [])
                f.setdefault('por_empresa', {})
                for emp, cods in por_emp.items():
                    b = f['por_empresa'].setdefault(emp, {'indicadores': [], 'acoes': []})
                    b['indicadores'] = cods
                    ligados += len(cods)
                if alvo:
                    f['indicadores'] = por_emp.get(alvo, [])
                    f['efetivos'] = por_emp.get(alvo, [])
                else:
                    todos_cods = []
                    for v in por_emp.values():
                        todos_cods += v
                    f['indicadores'] = todos_cods
                    f['efetivos'] = todos_cods
                o['fcs'] = fcs
        gravar(d)
        return jsonify({'ok': True, 'ligados': ligados, 'sem_par': sem_par})

    @app.route('/api/mandala/<mid>/estrutura', methods=['POST'])
    def mandala_estrutura(mid):
        """Reescreve objetivos e FCS da mandala a partir do Planejamento 2027
        (colunas Objetivo e FCS das planilhas anexadas).

        O que a planilha manda: o texto do objetivo, o texto do FCS e a ordem.
        O que é PRESERVADO, religado pelo nome: o plano de ação (projeto/ação)
        e os indicadores de cada FCS. FCS que existe na planilha e não existia
        é criado vazio, em vez de inventar indicador.

        Nada é apagado sem resposta: devolve o que foi preservado, o que nasceu
        novo e o que ficou sem par."""
        import unicodedata as _ud
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        c = request.get_json(silent=True) or {}
        estrutura = c.get('estrutura') or []
        if not isinstance(estrutura, list) or not estrutura:
            return erro('informe a estrutura (lista de objetivos com os FCS)')

        def nrm(t):
            t = _ud.normalize('NFKD', str(t or ''))
            t = ''.join(ch for ch in t if not _ud.combining(ch)).lower()
            return re.sub(r'[^a-z0-9]+', ' ', t).strip()

        d = carregar()
        m = next((x for x in d['mandalas'] if x['id'] == mid), None)
        if not m:
            return erro('mandala não encontrada', 404)

        # índice do que existe hoje: FCS por nome, objetivo por nome
        obj_antes = {}
        fcs_antes = {}
        por_quadrante = {}
        for q in m['quadrantes']:
            for o in q.get('objetivos') or []:
                obj_antes[nrm(o.get('nome'))] = o
                for f in (o.get('fcs') or []):
                    fcs_antes[nrm(f.get('nome'))] = f
                    tem_acao = (any((b.get('acoes') or [])
                                    for b in (f.get('por_empresa') or {}).values())
                                or bool(f.get('acoes')))
                    if tem_acao:
                        por_quadrante.setdefault(q['num'], []).append(f)
        acoes_antes = sum(len(b.get('acoes') or [])
                          for f in fcs_antes.values()
                          for b in (f.get('por_empresa') or {}).values())
        acoes_antes += sum(len(f.get('acoes') or []) for f in fcs_antes.values()
                           if not f.get('por_empresa'))

        usados = set()
        rel = {'objetivos': 0, 'fcs': 0, 'criados': 0, 'preservados': 0,
               'sem_quadrante': [], 'acoes_antes': acoes_antes}

        contagem = {}
        for q in m['quadrantes']:
            q['objetivos'] = []

        for est in estrutura:
            try:
                nq = int(est.get('num_q'))
            except Exception:
                nq = None
            q = None
            for cand in m['quadrantes']:
                if cand.get('num') == nq:
                    q = cand
                    break
            if not q:
                rel['sem_quadrante'].append(str(est.get('nome'))[:60])
                continue
            contagem[nq] = contagem.get(nq, 0) + 1
            num = '%d.%d' % (nq, contagem[nq])
            velho = obj_antes.get(nrm(est.get('nome')))
            o = {'id': (velho or {}).get('id') or ('%s-%s' % (mid, num.replace('.', ''))),
                 'num': num,
                 'nome': str(est.get('nome') or '').strip(),
                 'pilar': (velho or {}).get('pilar', 'fin'),
                 'pilar_cor': (velho or {}).get('pilar_cor'),
                 'pilar_nome': (velho or {}).get('pilar_nome'),
                 'fcs': []}
            for ix, ef in enumerate(est.get('fcs') or [], start=1):
                nome_f = str(ef.get('nome') or '').strip()
                antes = fcs_antes.get(nrm(nome_f))
                if antes and id(antes) not in usados:
                    usados.add(id(antes))
                    f = dict(antes)
                    f['nome'] = nome_f
                    rel['preservados'] += 1
                elif por_quadrante.get(nq):
                    # o texto do FCS mudou, mas é o mesmo quadrante (mesma
                    # frente do plano): herda o plano de ação que existia ali
                    # em vez de deixar a ação órfã.
                    herdeiro = por_quadrante[nq].pop(0)
                    usados.add(id(herdeiro))
                    f = dict(herdeiro)
                    f['nome'] = nome_f
                    rel['herdados'] = rel.get('herdados', 0) + 1
                else:
                    # nome novo: reaproveita o que já estava na MESMA posição,
                    # para não perder as ações de uma renomeação de texto
                    f = {'id': '%s-f%d' % (o['id'], ix), 'nome': nome_f,
                         'acoes': [], 'indicadores': [], 'por_empresa': {},
                         'auto': [], 'empresas_plano': list(m.get('empresas') or [])}
                    rel['criados'] += 1
                if ef.get('area'):
                    f['area'] = str(ef['area'])
                rel['fcs'] += 1
                o['fcs'].append(f)
            rel['objetivos'] += 1
            q['objetivos'].append(o)

        rel['acoes_depois'] = sum(len(b.get('acoes') or [])
                                  for q in m['quadrantes'] for o in q['objetivos']
                                  for f in (o.get('fcs') or [])
                                  for b in (f.get('por_empresa') or {}).values())
        rel['acoes_depois'] += sum(len(f.get('acoes') or [])
                                   for q in m['quadrantes'] for o in q['objetivos']
                                   for f in (o.get('fcs') or [])
                                   if not f.get('por_empresa'))
        gravar(d)
        return jsonify({'ok': True, **rel})

    @app.route('/api/mandala/<mid>/texto', methods=['PUT'])
    def mandala_texto(mid):
        """Edita o texto da mandala: missão, visão, valores e nome dos quadrantes."""
        u, err = exigir()
        if err:
            return err
        if not pode(u):
            return erro('seu acesso não permite editar a mandala', 403)
        c = request.get_json(silent=True) or {}
        d = carregar()
        alvo = next((m for m in d['mandalas'] if m['id'] == mid), None)
        if not alvo:
            return erro('mandala não encontrada', 404)
        antes = {k: alvo.get(k) for k in ('missao', 'visao', 'valores', 'subtitulo')}
        for k in ('missao', 'visao', 'subtitulo'):
            if k in c:
                alvo[k] = str(c.get(k) or '')
        if 'valores' in c:
            v = c.get('valores')
            if isinstance(v, str):
                v = [x.strip() for x in v.split('\n') if x.strip()]
            if isinstance(v, list):
                alvo['valores'] = [str(x).strip() for x in v if str(x).strip()]
        if 'quadrante' in c and 'curto' in c:
            num = str(c.get('quadrante'))
            for q in alvo['quadrantes']:
                if str(q.get('num')) == num:
                    q['curto'] = str(c.get('curto') or '')
                    if 'nome' in c:
                        q['nome'] = str(c.get('nome') or '')
        gravar(d)
        return jsonify({'ok': True, 'mandala': alvo})

    @app.route('/api/mandala/saude')
    def mandala_saude():
        d = carregar()
        return jsonify({'ok': True, 'mandalas': len(d['mandalas']),
                        'fcs': sum(len(o.get('fcs') or [])
                                   for m in d['mandalas']
                                   for q in m['quadrantes']
                                   for o in q['objetivos']),
                        'atualizado': d.get('_atualizado')})

    return {'carregar': carregar, 'por_empresa': por_empresa}
