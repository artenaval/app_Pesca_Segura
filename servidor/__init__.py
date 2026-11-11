# ==========================================
# PROJETO EXTENSIONISTA: PESCA SEGURA
# Autor: Allan Souza Alves | RU: 4879574
# ==========================================

import sqlite3
import threading
import time
from datetime import datetime

import requests
import schedule
import urllib3
from flask import Flask, jsonify

# Desativa avisos de certificado SSL do terminal
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ==========================================
# 1. CONFIGURAÇÕES
# ==========================================
LIMITE_VENTO_ATENCAO = 20.0
LIMITE_VENTO_PERIGO = 30.0
LIMITE_ONDA_ATENCAO = 1.5
LIMITE_ONDA_PERIGO = 2.5

app = Flask(__name__)

ultimo_status_mar = {
    "vento_nos": 0.0,
    "onda_metros": 0.00,
    "status_alerta": "CARREGANDO",
    "atualizado_em": "Aguardando dados da Boia RJ-4..."
}


# ==========================================
# 2. BANCO DE DADOS
# ==========================================
def inicializar_banco():
    conn = sqlite3.connect('pesca_segura.db', check_same_thread=False)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS historico_mar (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data_hora TEXT,
            vento_nos REAL,
            onda_metros REAL,
            status_alerta TEXT
        )
    ''')
    conn.commit()
    conn.close()


def salvar_no_banco(vento, onda, status, data_hora):
    conn = sqlite3.connect('pesca_segura.db', check_same_thread=False)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO historico_mar (data_hora, vento_nos, onda_metros, status_alerta)
        VALUES (?, ?, ?, ?)
    ''', (data_hora, vento, onda, status))
    conn.commit()
    conn.close()


# ==========================================
# 3. INTEGRAÇÃO SIMCOSTA (BOIA RJ-4 | ID 12)
# ==========================================
def buscar_dados_simcosta():
    try:
        agora = int(time.time())
        inicio = agora - 21600
        fim = agora + 10800
        headers = {'User-Agent': 'Mozilla/5.0'}

        url_meteo = (
            f"https://simcosta.furg.br/api/metereo_data?"
            f"boiaID=12&type=json&time1={inicio}&time2={fim}"
            f"&params=Average_wind_speed"
        )
        url_ocean = (
            f"https://simcosta.furg.br/api/oceanic_data?"
            f"boiaID=12&type=json&time1={inicio}&time2={fim}"
            f"&params=Hsig_Significant_Wave_Height_m"
        )

        resp_meteo = requests.get(
            url_meteo, headers=headers, timeout=20, verify=False
        ).json()
        resp_ocean = requests.get(
            url_ocean, headers=headers, timeout=20, verify=False
        ).json()

        vento_velocidade = None
        onda_altura = None

        # 1. Percorre a rota meteorológica do registro mais novo para o mais antigo
        if isinstance(resp_meteo, list):
            for leitura in reversed(resp_meteo):
                vento_bruto = leitura.get('Average_wind_speed')
                if vento_bruto is None:
                    vento_bruto = leitura.get('Avg_Wnd_Sp')
                if vento_bruto not in (None, 'NULL', ''):
                    try:
                        val_v = float(vento_bruto)
                        if val_v > 0:
                            # Se a API já retornar em nós, remova o * 1.94384
                            vento_velocidade = val_v * 1.94384
                            break
                    except ValueError:
                        pass

        # 2. Percorre a rota oceanográfica do registro mais novo para o mais antigo
        if isinstance(resp_ocean, list):
            for leitura in reversed(resp_ocean):
                onda_bruta = leitura.get('Hsig_Significant_Wave_Height_m')
                if onda_bruta is None:
                    onda_bruta = leitura.get('Hsig')
                if onda_bruta not in (None, 'NULL', ''):
                    try:
                        val_o = float(onda_bruta)
                        if val_o > 0:
                            onda_altura = val_o
                            break
                    except ValueError:
                        pass

        if vento_velocidade is None or onda_altura is None:
            raise Exception("Sem leituras válidas nas últimas 6 horas.")

        print("   ✅ Dados reais recebidos da boia RJ-4 (boiaID=12)!")
        return {
            "vento_velocidade": round(vento_velocidade, 1),
            "onda_altura": round(onda_altura, 2)
        }

    except Exception as e:
        print(f"   ⚠️ Aviso na leitura da API: {e}")
        return None


# ==========================================
# 4. MOTOR DE LÓGICA E API
# ==========================================
def analisar_condicoes_mar():
    global ultimo_status_mar

    horario_atual = datetime.now().strftime('%H:%M:%S')
    print(f"\n[{horario_atual}] Analisando condições do mar (Allan Alves - RU 4879574)...")
    dados = buscar_dados_simcosta()

    if not dados:
        return

    vento = dados['vento_velocidade']
    onda = dados['onda_altura']
    status = ""

    if vento >= LIMITE_VENTO_PERIGO or onda >= LIMITE_ONDA_PERIGO:
        status = "VERMELHO"
    elif vento <= LIMITE_VENTO_ATENCAO and onda <= LIMITE_ONDA_ATENCAO:
        status = "VERDE"
    else:
        status = "AMARELO"

    data_completa = datetime.now().strftime('%d/%m/%Y %H:%M:%S')

    ultimo_status_mar = {
        "vento_nos": vento,
        "onda_metros": onda,
        "status_alerta": status,
        "atualizado_em": data_completa
    }

    salvar_no_banco(vento, onda, status, data_completa)
    print(f"   -> Registro salvo | Status: {status} | Vento: {vento}kt | Onda: {onda:.2f}m")


# ==========================================
# 5. ROTA DA API, FRONT-END E EXECUÇÃO
# ==========================================
@app.route('/api/status', methods=['GET'])
def enviar_status():
    try:
        conn = sqlite3.connect('pesca_segura.db', check_same_thread=False)
        cursor = conn.cursor()
        cursor.execute('''
            SELECT vento_nos, onda_metros, status_alerta, data_hora
            FROM historico_mar
            ORDER BY id DESC LIMIT 1
        ''')
        linha = cursor.fetchone()
        conn.close()

        if linha:
            dados_atuais = {
                "vento_nos": linha[0],
                "onda_metros": linha[1],
                "status_alerta": linha[2],
                "atualizado_em": linha[3]
            }
        else:
            dados_atuais = ultimo_status_mar
    except Exception:
        dados_atuais = ultimo_status_mar

    resposta = jsonify(dados_atuais)
    resposta.headers.add('Access-Control-Allow-Origin', '*')
    resposta.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
    return resposta


@app.route('/', methods=['GET'])
def tela_aplicativo():
    return """
<!DOCTYPE html>
<html lang="pt-BR">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Pesca Segura - Painel Náutico</title>
    <style>
        * {
            box-sizing: border-box;
            margin: 0;
            padding: 0;
            font-family: 'Segoe UI', Roboto, Arial, sans-serif;
            user-select: none;
        }
        body {
            background: linear-gradient(160deg, #0f2027, #203a43, #2c5364);
            color: #ffffff;
            min-height: 100vh;
            display: flex;
            justify-content: center;
            align-items: center;
            padding: 12px;
            transition: background 0.5s ease;
        }
        .app-shell {
            width: 100%;
            max-width: 400px;
            background: rgba(15, 23, 42, 0.75);
            backdrop-filter: blur(12px);
            border: 1px solid rgba(255, 255, 255, 0.18);
            border-radius: 28px;
            overflow: hidden;
            box-shadow: 0 20px 40px rgba(0, 0, 0, 0.45);
            display: flex;
            flex-direction: column;
        }
        header {
            background: rgba(0, 0, 0, 0.35);
            padding: 18px 16px 14px;
            text-align: center;
            border-bottom: 1px solid rgba(255, 255, 255, 0.1);
        }
        .live-badge {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: rgba(255, 255, 255, 0.12);
            padding: 4px 12px;
            border-radius: 20px;
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 0.8px;
            margin-bottom: 8px;
            color: #a7f3d0;
        }
        .dot {
            width: 8px;
            height: 8px;
            background: #10b981;
            border-radius: 50%;
            box-shadow: 0 0 8px #10b981;
        }
        header h1 {
            font-size: 17px;
            font-weight: 800;
            letter-spacing: 0.5px;
        }
        header p {
            font-size: 12px;
            color: rgba(255, 255, 255, 0.7);
            margin-top: 4px;
        }
        main {
            padding: 22px 20px;
            display: flex;
            flex-direction: column;
            align-items: center;
            text-align: center;
        }
        /* Semáforo de 3 luzes */
        .semaforo {
            display: flex;
            gap: 16px;
            background: rgba(0, 0, 0, 0.45);
            padding: 12px 22px;
            border-radius: 50px;
            border: 1px solid rgba(255, 255, 255, 0.15);
            margin-bottom: 18px;
        }
        .luz {
            width: 38px;
            height: 38px;
            border-radius: 50%;
            opacity: 0.2;
            transition: all 0.4s ease;
        }
        .luz.vermelha { background: #ef4444; }
        .luz.amarela { background: #f59e0b; }
        .luz.verde { background: #10b981; }
        .luz.ativa.vermelha {
            opacity: 1;
            box-shadow: 0 0 22px #ef4444, inset 0 0 8px #fff;
            transform: scale(1.08);
        }
        .luz.ativa.amarela {
            opacity: 1;
            box-shadow: 0 0 22px #f59e0b, inset 0 0 8px #fff;
            transform: scale(1.08);
        }
        .luz.ativa.verde {
            opacity: 1;
            box-shadow: 0 0 22px #10b981, inset 0 0 8px #fff;
            transform: scale(1.08);
        }
        .sinal-badge {
            padding: 8px 26px;
            border-radius: 30px;
            font-size: 24px;
            font-weight: 900;
            letter-spacing: 1.2px;
            margin-bottom: 12px;
            background: rgba(255, 255, 255, 0.15);
            border: 1px solid rgba(255, 255, 255, 0.25);
        }
        .msg {
            font-size: 16px;
            line-height: 1.45;
            font-weight: 600;
            color: rgba(255, 255, 255, 0.92);
            margin-bottom: 22px;
            white-space: pre-line;
        }
        .painel {
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 12px;
            width: 100%;
            margin-bottom: 18px;
        }
        .card {
            background: rgba(255, 255, 255, 0.1);
            border: 1px solid rgba(255, 255, 255, 0.2);
            border-radius: 18px;
            padding: 16px 12px;
            display: flex;
            flex-direction: column;
            align-items: center;
        }
        .card-icon {
            font-size: 24px;
            margin-bottom: 6px;
        }
        .card-label {
            font-size: 11px;
            font-weight: 700;
            letter-spacing: 0.6px;
            color: rgba(255, 255, 255, 0.7);
            margin-bottom: 6px;
        }
        .card-val {
            font-size: 24px;
            font-weight: 900;
        }
        .legenda {
            width: 100%;
            background: rgba(0, 0, 0, 0.28);
            border-radius: 14px;
            padding: 10px 14px;
            font-size: 11px;
            color: rgba(255, 255, 255, 0.75);
            display: flex;
            justify-content: space-between;
            margin-bottom: 16px;
        }
        footer {
            font-size: 12px;
            color: rgba(255, 255, 255, 0.65);
            line-height: 1.5;
        }
    </style>
</head>
<body>
    <div class="app-shell">
        <header>
            <div class="live-badge"><span class="dot"></span> Telemetria SiMCosta • RJ-4</div>
            <h1>PESCA SEGURA - PONTA DA ARMAÇÃO</h1>
            <p>Allan Souza Alves | RU: 4879574</p>
        </header>
        <main>
            <div class="semaforo">
                <div id="luz-vermelha" class="luz vermelha"></div>
                <div id="luz-amarela" class="luz amarela"></div>
                <div id="luz-verde" class="luz verde"></div>
            </div>

            <div id="sinal" class="sinal-badge">CARREGANDO</div>
            <div id="msg" class="msg">Consultando Boia RJ-4...</div>

            <div class="painel">
                <div class="card">
                    <div class="card-icon">💨</div>
                    <span class="card-label">VENTO MÉDIO</span>
                    <strong id="vento" class="card-val">0.0 nós</strong>
                </div>
                <div class="card">
                    <div class="card-icon">🌊</div>
                    <span class="card-label">ALTURA DA ONDA</span>
                    <strong id="onda" class="card-val">0.00 m</strong>
                </div>
            </div>

            <div class="legenda">
                <span>🟢 Seguro: ≤20kt | ≤1.5m</span>
                <span>🟡 Atenção</span>
                <span>🔴 Perigo: ≥30kt | ≥2.5m</span>
            </div>

            <footer>
                Fonte Oficial: Boia RJ-4 (Proximidades da Ilha de Cotunduba)<br>
                <span id="data">Sincronizando...</span>
            </footer>
        </main>
    </div>

    <script>
        async function carregar() {
            const res = await fetch('/api/status?t=' + Date.now(), { cache: 'no-store' });
            const d = await res.json();
            document.getElementById('vento').innerText = Number(d.vento_nos).toFixed(1) + ' nós';
            document.getElementById('onda').innerText = Number(d.onda_metros).toFixed(2) + ' m';
            document.getElementById('sinal').innerText = 'SINAL ' + d.status_alerta;
            document.getElementById('data').innerText = 'Última leitura: ' + d.atualizado_em;

            document.getElementById('luz-verde').classList.remove('ativa');
            document.getElementById('luz-amarela').classList.remove('ativa');
            document.getElementById('luz-vermelha').classList.remove('ativa');

            if (d.status_alerta === 'VERDE') {
                document.body.style.background = 'linear-gradient(160deg, #064e3b, #047857, #065f46)';
                document.getElementById('luz-verde').classList.add('ativa');
                document.getElementById('msg').innerText = 'MAR SEGURO PARA NAVEGAÇÃO\\nCondições favoráveis na costa.';
            } else if (d.status_alerta === 'AMARELO') {
                document.body.style.background = 'linear-gradient(160deg, #78350f, #b45309, #92400e)';
                document.getElementById('luz-amarela').classList.add('ativa');
                document.getElementById('msg').innerText = 'ATENÇÃO NO MAR\\nVento ou ondulação moderada.';
            } else if (d.status_alerta === 'VERMELHO') {
                document.body.style.background = 'linear-gradient(160deg, #7f1d1d, #b91c1c, #991b1b)';
                document.getElementById('luz-vermelha').classList.add('ativa');
                document.getElementById('msg').innerText = 'PERIGO - NÃO NAVEGUE!\\nMar agitado ou ventos fortes.';
            }
        }
        carregar();
        setInterval(carregar, 3000);
    </script>
</body>
</html>
"""


def loop_do_agendador():
    analisar_condicoes_mar()
    schedule.every(10).minutes.do(analisar_condicoes_mar)
    while True:
        schedule.run_pending()
        time.sleep(1)


# Inicializa o banco e a thread fora do __main__ para rodar também na nuvem
inicializar_banco()
thread_motor = threading.Thread(target=loop_do_agendador)
thread_motor.daemon = True
thread_motor.start()

if __name__ == "__main__":
    print("\n🚀 API do Pesca Segura no ar! (Allan Souza Alves - RU 4879574)")
    app.run(host='0.0.0.0', port=5050)
