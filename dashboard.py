import streamlit as st
import pandas as pd
import sqlite3
from pathlib import Path
import io
import os
import plotly.express as px
import plotly.graph_objects as go
from dateutil.relativedelta import relativedelta
from scipy.stats import linregress
from dotenv import load_dotenv

import smtplib
from email.message import EmailMessage

# Carrega as senhas do arquivo .env
load_dotenv()

st.set_page_config(page_title="Fechamento Eficácia", layout="wide", page_icon="💊")
DB_PATH = Path(__file__).resolve().parent / "data" / "processed" / "base_fechamentos.db"

def carregar_dados():
    if not DB_PATH.exists(): return pd.DataFrame()
    conn = sqlite3.connect(DB_PATH)
    df = pd.read_sql("SELECT * FROM resultados_consolidados", conn)
    conn.close()
    
    colunas_texto = ['Data inicial', 'Data Fim', 'Filial de Origem', 'Nome da Loja', 'CHECK1', 'CHECK2']
    for col in df.columns:
        if col not in colunas_texto:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0.0)
            
    df['Data Fim DT'] = pd.to_datetime(df['Data Fim'], format='%d/%m/%Y', errors='coerce')
    df = df.sort_values(by=['Data Fim DT', 'Filial de Origem'])
    df['CMV Total'] = df['CMV Revenda'] + df['CMV Requisicao Final']
    
    df['Mês/Ano'] = df['Data Fim DT'].dt.strftime('%m/%Y')
    return df

def fmt_br(val, prefix="R$ ", precision=0):
    if pd.isna(val) or val is None: return ""
    v = f"{val:,.{precision}f}".replace(',', 'X').replace('.', ',').replace('X', '.')
    return f"{prefix}{v}"

def calcular_variacao(atual, anterior):
    if anterior == 0 or pd.isna(anterior): return "+0,0%"
    var = (atual / anterior - 1) * 100
    sinal = "+" if var > 0 else ""
    return f"{sinal}{var:,.1f}%".replace('.', ',')

def proteger_eixo_x(fig, df_coluna):
    min_v, max_v = df_coluna.min(), df_coluna.max()
    limite_inf = min_v * 1.45 if min_v < 0 else 0
    limite_sup = max_v * 1.45 if max_v > 0 else 0
    if limite_inf == 0 and limite_sup == 0: limite_sup = 1
    fig.update_xaxes(range=[limite_inf, limite_sup])
    return fig

# --- MOTOR DE GRÁFICOS WEB ---
def construir_graficos_tela(df_historico, df_atual, df_anterior, periodo_selecionado, periodo_anterior, loja_selecionada):
    figs = {}
    if not periodo_anterior or df_anterior.empty: return figs
    
    df_comp = pd.merge(df_atual, df_anterior, on='Nome da Loja', how='outer', suffixes=('_AT', '_ANT')).fillna(0)
    
    if loja_selecionada == "Toda a Rede": df_comp_charts = df_comp[df_comp['Nome da Loja'] != 'Drogaria'].copy()
    else: df_comp_charts = df_comp.copy()
    
    vdu_ant = df_comp['Venda Total_ANT'].sum() / df_anterior['Qtde Dias Uteis'].max() if df_anterior['Qtde Dias Uteis'].max() > 0 else 0
    vdu_at = df_comp['Venda Total_AT'].sum() / df_atual['Qtde Dias Uteis'].max() if df_atual['Qtde Dias Uteis'].max() > 0 else 0
    var_vdu = calcular_variacao(vdu_at, vdu_ant)
    
    venda_ant, desc_ant = df_comp['Venda Total_ANT'].sum(), df_comp['Desconto Total_ANT'].sum()
    p_ant = (desc_ant / (venda_ant + desc_ant)) * 100 if (venda_ant + desc_ant) > 0 else 0
    venda_at, desc_at = df_comp['Venda Total_AT'].sum(), df_comp['Desconto Total_AT'].sum()
    p_at = (desc_at / (venda_at + desc_at)) * 100 if (venda_at + desc_at) > 0 else 0
    var_desc = calcular_variacao(p_at, p_ant)
    
    margem_ant, margem_at = df_comp['Margem Bruta Total_ANT'].sum(), df_comp['Margem Bruta Total_AT'].sum()
    var_margem = calcular_variacao(margem_at, margem_ant)
    
    cmv_ant, cmv_at = df_comp['CMV Total_ANT'].sum(), df_comp['CMV Total_AT'].sum()
    mk_ant = venda_ant / cmv_ant if cmv_ant > 0 else 0
    mk_at = venda_at / cmv_at if cmv_at > 0 else 0
    var_mk = calcular_variacao(mk_at, mk_ant)

    df_grp_vdu = df_historico.groupby('Data Fim').agg({'Venda Total':'sum', 'Qtde Dias Uteis':'max', 'Data Fim DT':'first'}).reset_index().sort_values('Data Fim DT')
    df_grp_vdu['Venda/DU'] = df_grp_vdu['Venda Total'] / df_grp_vdu['Qtde Dias Uteis']
    fig1 = px.line(df_grp_vdu, x='Data Fim', y='Venda/DU', markers=True, text=df_grp_vdu['Venda/DU'].apply(lambda x: fmt_br(x)), title=f"1. Venda/Dia Útil da Seleção (Variação Atual: {var_vdu})")
    fig1.update_traces(textposition='top center', line_color='#1f77b4', cliponaxis=False)
    fig1.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, b=20, r=40))
    figs['fig1'] = fig1

    df_c2 = pd.DataFrame({'Métrica': ['Venda Total', 'Venda Total', 'Desconto Total', 'Desconto Total'], 'Período': [periodo_anterior, periodo_selecionado, periodo_anterior, periodo_selecionado], 'Valor': [df_comp['Venda Total_ANT'].sum(), df_comp['Venda Total_AT'].sum(), df_comp['Desconto Total_ANT'].sum(), df_comp['Desconto Total_AT'].sum()]})
    fig2 = px.bar(df_c2, x='Métrica', y='Valor', color='Período', barmode='group', text=df_c2['Valor'].apply(lambda x: fmt_br(x)), title="2. Vendas e Descontos Acumulados")
    fig2.update_traces(textposition='outside', cliponaxis=False); fig2.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig2'] = fig2

    df_c3 = pd.DataFrame({'Período': [periodo_anterior, periodo_selecionado], '%': [p_ant, p_at]})
    fig3 = px.bar(df_c3, x='Período', y='%', color='Período', text=df_c3['%'].apply(lambda x: fmt_br(x, "", 1) + "%"), title=f"3. % Desconto Concedido - Variação de {var_desc}")
    fig3.update_traces(textposition='outside', cliponaxis=False); fig3.update_layout(showlegend=False, xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig3'] = fig3

    df_comp_charts['% Desc_ANT'] = (df_comp_charts['Desconto Total_ANT'] / (df_comp_charts['Venda Total_ANT'] + df_comp_charts['Desconto Total_ANT'])) * 100
    df_comp_charts['% Desc_AT'] = (df_comp_charts['Desconto Total_AT'] / (df_comp_charts['Venda Total_AT'] + df_comp_charts['Desconto Total_AT'])) * 100
    df_c4 = pd.melt(df_comp_charts, id_vars=['Nome da Loja'], value_vars=['% Desc_ANT', '% Desc_AT'], var_name='Período', value_name='%').fillna(0)
    df_c4['Período'] = df_c4['Período'].map({'% Desc_ANT': periodo_anterior, '% Desc_AT': periodo_selecionado})
    fig4 = px.bar(df_c4, x='Nome da Loja', y='%', color='Período', barmode='group', text=df_c4['%'].apply(lambda x: fmt_br(x, "", 0) + "%"), title="4. % Desconto por Loja")
    fig4.update_traces(textposition='outside', cliponaxis=False); fig4.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig4'] = fig4

    df_comp_charts['Dif_Venda'] = df_comp_charts['Venda Total_AT'] - df_comp_charts['Venda Total_ANT']
    df_c5 = df_comp_charts.sort_values('Dif_Venda')
    df_c5['Status'] = df_c5['Dif_Venda'].apply(lambda x: 'Queda' if x < 0 else 'Crescimento')
    fig5 = px.bar(df_c5, y='Nome da Loja', x='Dif_Venda', orientation='h', color='Status', color_discrete_map={'Queda':'#EF553B', 'Crescimento':'#00CC96'}, text=df_c5['Dif_Venda'].apply(lambda x: fmt_br(x)), title="5. Ranking Diferença de Vendas")
    fig5.update_traces(textposition='outside', cliponaxis=False); fig5 = proteger_eixo_x(fig5, df_c5['Dif_Venda'])
    fig5.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=50, b=20))
    figs['fig5'] = fig5

    df_c6 = pd.DataFrame({'Período': [periodo_anterior, periodo_selecionado], 'Margem': [margem_ant, margem_at]})
    fig6 = px.bar(df_c6, x='Período', y='Margem', color='Período', text=df_c6['Margem'].apply(lambda x: fmt_br(x)), title=f"6. Margem Total da Seleção - Variação de {var_margem}")
    fig6.update_traces(textposition='outside', cliponaxis=False); fig6.update_layout(showlegend=False, xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig6'] = fig6

    df_c7 = pd.melt(df_comp_charts, id_vars=['Nome da Loja'], value_vars=['Margem Bruta Total_ANT', 'Margem Bruta Total_AT'], var_name='Período', value_name='Margem').fillna(0)
    df_c7['Período'] = df_c7['Período'].map({'Margem Bruta Total_ANT': periodo_anterior, 'Margem Bruta Total_AT': periodo_selecionado})
    fig7 = px.bar(df_c7, x='Nome da Loja', y='Margem', color='Período', barmode='group', text=df_c7['Margem'].apply(lambda x: fmt_br(x)), title="7. Margem por Loja (Comparativo)")
    fig7.update_traces(textposition='outside', cliponaxis=False); fig7.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig7'] = fig7

    df_comp_charts['Dif_Margem'] = df_comp_charts['Margem Bruta Total_AT'] - df_comp_charts['Margem Bruta Total_ANT']
    df_c8 = df_comp_charts.sort_values('Dif_Margem')
    total_dif = df_c8['Dif_Margem'].sum()
    df_c8 = pd.concat([df_c8, pd.DataFrame([{'Nome da Loja': 'TOTAL SELEÇÃO', 'Dif_Margem': total_dif}])], ignore_index=True)
    df_c8['Status'] = df_c8['Dif_Margem'].apply(lambda x: 'Queda' if x < 0 else 'Crescimento')
    fig8 = px.bar(df_c8, y='Nome da Loja', x='Dif_Margem', orientation='h', color='Status', color_discrete_map={'Queda':'#EF553B', 'Crescimento':'#00CC96'}, text=df_c8['Dif_Margem'].apply(lambda x: fmt_br(x)), title="8. Ranking Diferenças de Margem")
    fig8.update_traces(textposition='outside', cliponaxis=False); fig8 = proteger_eixo_x(fig8, df_c8['Dif_Margem'])
    fig8.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=50, b=20))
    figs['fig8'] = fig8

    df_c9 = pd.DataFrame({'Período': [periodo_anterior, periodo_selecionado], 'Markup': [mk_ant, mk_at]})
    fig9 = px.line(df_c9, x='Período', y='Markup', markers=True, text=df_c9['Markup'].apply(lambda x: fmt_br(x, "", 2)), title=f"9. Markup Total da Seleção - Variação de {var_mk}")
    fig9.update_traces(textposition='top center', line_color='#AB63FA', cliponaxis=False); fig9.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig9'] = fig9

    df_c10 = pd.melt(df_comp_charts, id_vars=['Nome da Loja'], value_vars=['Markup Total_ANT', 'Markup Total_AT'], var_name='Período', value_name='Markup').fillna(0)
    df_c10['Período'] = df_c10['Período'].map({'Markup Total_ANT': periodo_anterior, 'Markup Total_AT': periodo_selecionado})
    fig10 = px.bar(df_c10, x='Nome da Loja', y='Markup', color='Período', barmode='group', text=df_c10['Markup'].apply(lambda x: fmt_br(x, "", 1)), title="10. Markup por Loja")
    fig10.update_traces(textposition='outside', cliponaxis=False); fig10.update_layout(xaxis_title="", yaxis_title="", margin=dict(t=50, r=40))
    figs['fig10'] = fig10

    df_comp_charts['Dif_MK'] = df_comp_charts['Markup Total_AT'] - df_comp_charts['Markup Total_ANT']
    df_c11 = df_comp_charts.sort_values('Dif_MK')
    df_c11['Status'] = df_c11['Dif_MK'].apply(lambda x: 'Queda' if x < 0 else 'Crescimento')
    fig11 = px.bar(df_c11, y='Nome da Loja', x='Dif_MK', orientation='h', color='Status', color_discrete_map={'Queda':'#EF553B', 'Crescimento':'#00CC96'}, text=df_c11['Dif_MK'].apply(lambda x: fmt_br(x, "", 2)), title="11. Ranking Diferença de Markup")
    fig11.update_traces(textposition='outside', cliponaxis=False); fig11 = proteger_eixo_x(fig11, df_c11['Dif_MK'])
    fig11.update_layout(xaxis_title="", yaxis_title="", margin=dict(l=20, r=120, t=50, b=20))
    figs['fig11'] = fig11

    return figs


# --- O MOTOR DE E-MAIL (HTML PURO) ---
def enviar_email_executivo_html(df_mes, df_anterior, periodo_selecionado, periodo_anterior, loja_selecionada):
    remetente = os.getenv("EMAIL_REMETENTE")
    senha = os.getenv("EMAIL_SENHA")
    destino = os.getenv("EMAIL_DESTINO_FIXO")
    
    if not remetente or not senha or not destino: return False, "Credenciais ausentes no .env!"
        
    try:
        dt_inicial = df_mes['Data inicial'].iloc[0] if not df_mes.empty else "N/A"
        dt_final = df_mes['Data Fim'].iloc[0] if not df_mes.empty else periodo_selecionado
        
        df_erros = df_mes[(df_mes['CHECK1'] == 'ERRO') | (df_mes['CHECK2'] == 'ERRO')]
        if not df_erros.empty:
            filiais = ", ".join(df_erros['Nome da Loja'].unique())
            alerta_erros_html = f"<div style='background-color: #ffe6e6; padding: 15px; border-left: 6px solid #ff4d4d; margin-bottom: 20px;'><h3 style='color: #cc0000; margin-top: 0;'>❌ ALERTA CRÍTICO: ERRO DE CMV</h3><p style='color: #cc0000; margin-bottom: 0;'><b>Custo da Mercadoria superou a Venda</b> nas filiais: <b>{filiais}</b>.</p></div>"
        else:
            alerta_erros_html = "<div style='background-color: #e6ffe6; padding: 10px; border-left: 5px solid #00cc66; margin-bottom: 20px;'><p style='color: #009933; margin: 0;'><b>✅ Auditoria Limpa:</b> Nenhum erro detectado.</p></div>"

        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
            df_mes.drop(columns=['Data Fim DT', 'CMV Total', 'Mês/Ano'], errors='ignore').to_excel(writer, index=False, sheet_name='Consolidado')
        anexo_excel = buffer.getvalue()
        
        df_comp = pd.merge(df_mes, df_anterior, on='Nome da Loja', how='outer', suffixes=('_AT', '_ANT')).fillna(0)
        if loja_selecionada == "Toda a Rede": df_comp_charts = df_comp[df_comp['Nome da Loja'] != 'Drogaria'].copy()
        else: df_comp_charts = df_comp.copy()
        
        venda = fmt_br(df_mes['Venda Total'].sum(), precision=2)
        cmv_rev = fmt_br(df_mes['CMV Revenda'].sum(), precision=2)
        cmv_req = fmt_br(df_mes['CMV Requisicao Final'].sum(), precision=2)
        margem = fmt_br(df_mes['Margem Bruta Total'].sum(), precision=2)
        
        vdu_ant = df_comp['Venda Total_ANT'].sum() / df_anterior['Qtde Dias Uteis'].max() if not df_anterior.empty and df_anterior['Qtde Dias Uteis'].max() > 0 else 0
        vdu_at = df_comp['Venda Total_AT'].sum() / df_mes['Qtde Dias Uteis'].max() if df_mes['Qtde Dias Uteis'].max() > 0 else 0
        var_vdu = calcular_variacao(vdu_at, vdu_ant)
        
        margem_ant, margem_at = df_comp['Margem Bruta Total_ANT'].sum(), df_comp['Margem Bruta Total_AT'].sum()
        var_margem = calcular_variacao(margem_at, margem_ant)
        
        tabelas_html = ""
        if loja_selecionada == "Toda a Rede" or len(df_comp_charts) > 1:
            df_comp_charts['Dif_Venda'] = df_comp_charts['Venda Total_AT'] - df_comp_charts['Venda Total_ANT']
            df_comp_charts['Dif_Margem'] = df_comp_charts['Margem Bruta Total_AT'] - df_comp_charts['Margem Bruta Total_ANT']
            
            def gerar_tabela(df, col, titulo):
                html = f"<h4 style='color: #2c3e50; border-bottom: 1px solid #ccc; padding-bottom: 5px; margin-top: 30px;'>{titulo}</h4><table style='width: 100%; border-collapse: collapse; margin-bottom: 20px;'>"
                for _, row in df[['Nome da Loja', col]].sort_values(col, ascending=False).iterrows():
                    val = row[col]
                    cor = "#009933" if val >= 0 else "#cc0000"
                    html += f"<tr><td style='padding: 8px; border-bottom: 1px solid #eee;'>{row['Nome da Loja']}</td><td style='padding: 8px; text-align: right; color: {cor}; font-weight: bold;'>{'+' if val>=0 else ''}{fmt_br(val)}</td></tr>"
                return html + "</table>"

            tabelas_html += gerar_tabela(df_comp_charts, 'Dif_Venda', "📊 Ranking: Diferença de Vendas")
            tabelas_html += gerar_tabela(df_comp_charts, 'Dif_Margem', "💰 Ranking: Diferença de Margem")
        
        msg = EmailMessage()
        msg['Subject'] = f'📊 Fechamento Executivo [{loja_selecionada}] - {dt_inicial} a {dt_final}'
        msg['From'] = remetente
        msg['To'] = destino
        
        corpo_html = f"""
        <html>
            <body style="font-family: Arial, sans-serif; color: #333; max-width: 800px; margin: auto; line-height: 1.6;">
                <h2 style="color: #2c3e50;">Resumo Operacional: {loja_selecionada}</h2>
                <p>Análise validada desde <b>{dt_inicial}</b> até <b>{dt_final}</b>.</p>
                {alerta_erros_html}
                <div style="background-color: #f8f9fa; padding: 20px; border-radius: 8px; border-left: 6px solid #1f77b4; margin-bottom: 30px;">
                    <h3 style="margin-top: 0; color: #2c3e50;">Resultados da Seleção</h3>
                    <p><b>Venda Total:</b> <span style="float: right;">{venda}</span></p>
                    <p><b>CMV Revenda:</b> <span style="float: right;">{cmv_rev}</span></p>
                    <p><b>CMV Requisição Líquido:</b> <span style="float: right;">{cmv_req}</span></p>
                    <hr style="border-top: 1px solid #ccc;">
                    <p style="font-size: 16px;"><b>Margem Bruta Total:</b> <span style="float: right;">{margem}</span></p>
                </div>
                <h3 style="color: #2c3e50;">📈 Principais KPIs</h3>
                <p><b>Venda/Dia Útil:</b> <span style="color: {'#009933' if '+' in var_vdu else '#cc0000'}; font-weight: bold;">{var_vdu}</span> vs Período Anterior.</p>
                <p><b>Margem Global:</b> <span style="color: {'#009933' if '+' in var_margem else '#cc0000'}; font-weight: bold;">{var_margem}</span> vs Período Anterior.</p>
                {tabelas_html}
                <div style="background-color: #eef2f5; padding: 15px; border-radius: 8px; text-align: center; margin-top: 40px;">
                    <p style="margin: 0; font-size: 14px; color: #555;"><b>Acesse o painel web para ver o Novo Módulo DRE (Forecast de Run-Rate).</b></p>
                </div>
            </body>
        </html>
        """
        msg.add_alternative(corpo_html, subtype='html')
        msg.add_attachment(anexo_excel, maintype='application', subtype='vnd.openxmlformats-officedocument.spreadsheetml.sheet', filename=f'Fechamento_{dt_final.replace("/", "-")}.xlsx')
        
        with smtplib.SMTP_SSL('smtp.gmail.com', 465) as smtp:
            smtp.login(remetente, senha)
            smtp.send_message(msg)
            
        return True, "Report Enviado sem imagens pesadas, 10x mais rápido!"
    except Exception as e:
        return False, f"Falha no e-mail: {str(e)}"


# === EXECUÇÃO DA INTERFACE PRINCIPAL ===
st.title("📊 Painel Executivo - Farmácia Eficácia")

df_geral = carregar_dados()

if df_geral.empty:
    st.warning("⚠️ Execute o 'main.py' para popular o banco de dados.")
else:
    with st.sidebar:
        st.header("⚙️ Configurações")
        
        # Filtro de Unidade
        lojas_unicas = sorted(df_geral['Nome da Loja'].unique().tolist())
        loja_selecionada = st.selectbox("🏬 Filtrar por Unidade:", ["Toda a Rede"] + lojas_unicas)
        
        if loja_selecionada != "Toda a Rede": df_historico = df_geral[df_geral['Nome da Loja'] == loja_selecionada].copy()
        else: df_historico = df_geral.copy()
            
        periodos_cronologicos = df_historico['Data Fim'].drop_duplicates().tolist()
        opcoes_periodos = periodos_cronologicos[::-1]
        
        st.markdown("---")
        periodo_selecionado = st.selectbox("Selecione o Período Base (Atual):", opcoes_periodos)
        
        try:
            dt_base = pd.to_datetime(periodo_selecionado, format="%d/%m/%Y")
            str_alvo = (dt_base - relativedelta(months=1)).strftime("%d/%m/%Y")
            idx_sugerido = opcoes_periodos.index(str_alvo) if str_alvo in opcoes_periodos else (opcoes_periodos.index(periodo_selecionado) + 1 if len(opcoes_periodos) > 1 else 0)
        except:
            idx_sugerido = 1 if len(opcoes_periodos) > 1 else 0
            
        idx_sugerido = min(idx_sugerido, len(opcoes_periodos) - 1)
        periodo_anterior = st.selectbox("Selecione o Período de Comparação:", opcoes_periodos, index=idx_sugerido)
        
        modo_auditoria = st.toggle("🔎 Ativar Modo Auditoria (Tabelas)")
        
        st.markdown("---")
        st.markdown(f"### 📌 Resumo Fixo ({loja_selecionada})")
        df_atual = df_historico[df_historico['Data Fim'] == periodo_selecionado].copy()
        
        st.metric("Venda Total", fmt_br(df_atual['Venda Total'].sum(), precision=2))
        st.metric("CMV Revenda", fmt_br(df_atual['CMV Revenda'].sum(), precision=2))
        st.metric("CMV Requisição (Líquido)", fmt_br(df_atual['CMV Requisicao Final'].sum(), precision=2))
        st.markdown("---")
        
        df_ant = df_historico[df_historico['Data Fim'] == periodo_anterior].copy() if periodo_anterior else pd.DataFrame()
        
        if st.button("📧 Enviar Report Rápido (Tabelas)", use_container_width=True):
            if not periodo_anterior: st.error("Período inválido.")
            else:
                with st.spinner("Gerando E-mail Data-Driven..."):
                    sucesso, msg = enviar_email_executivo_html(df_atual, df_ant, periodo_selecionado, periodo_anterior, loja_selecionada)
                    if sucesso: st.success(msg)
                    else: st.error(msg)

    dicionario_de_graficos_tela = construir_graficos_tela(df_historico, df_atual, df_ant, periodo_selecionado, periodo_anterior, loja_selecionada)

    aba_matriz, aba_auditoria, aba_evolutivo, aba_forecast = st.tabs([
        "📋 Matriz Consolidada", 
        "🚨 Auditoria e Alertas", 
        "📈 Inteligência de Negócios (BI)",
        "🔮 Forecasting e DRE Projetada"
    ])

    with aba_matriz:
        df_tela = df_atual.copy()
        def formatar_celula(coluna, valor):
            if pd.isna(valor): return "-"
            if coluna == '% Desconto': return f"{valor * 100:,.0f}%"
            elif coluna == 'Markup Total': return f"{valor:,.2f}".replace('.', ',')
            elif coluna == 'Qtde Dias Uteis': return f"{valor:,.1f}".replace('.', ',')
            elif coluna in ['Filial de Origem', 'Semana do ano']: return str(int(valor))
            elif isinstance(valor, float) or isinstance(valor, int):
                if round(float(valor), 2) == 0: return "R$ -"
                return fmt_br(valor, precision=2)
            return valor
            
        df_mostrar = df_tela.drop(columns=['Data Fim DT', 'CMV Total', 'Mês/Ano'], errors='ignore')
        for c in df_mostrar.columns:
            if c not in ['Data inicial', 'Data Fim', 'Nome da Loja', 'CHECK1', 'CHECK2']:
                df_mostrar[c] = df_mostrar.apply(lambda row: formatar_celula(c, row[c]), axis=1)
        st.dataframe(df_mostrar, use_container_width=True, hide_index=True, height=int((len(df_mostrar) + 1.5) * 36))

    with aba_auditoria:
        df_ana = df_atual[df_atual['Deducao CMV ANA'] > 0]
        col1, col2 = st.columns(2)
        with col1:
            st.error("❌ ALERTA CRÍTICO: CMV Maior que a Venda")
            if not df_atual[df_atual['CHECK1'] == 'ERRO'].empty: st.dataframe(df_atual[df_atual['CHECK1'] == 'ERRO'][['Nome da Loja', 'Venda Revenda', 'CMV Revenda']], hide_index=True)
            if not df_atual[df_atual['CHECK2'] == 'ERRO'].empty: st.dataframe(df_atual[df_atual['CHECK2'] == 'ERRO'][['Nome da Loja', 'Venda Requisição', 'CMV Requisição']], hide_index=True)
            if df_atual[df_atual['CHECK1'] == 'ERRO'].empty and df_atual[df_atual['CHECK2'] == 'ERRO'].empty: st.success("Nenhum erro estrutural.")
        with col2:
            st.warning("⚠️ Deduções Aplicadas (CMV ANA)")
            if not df_ana.empty: st.dataframe(df_ana[['Nome da Loja', 'Deducao CMV ANA']], hide_index=True)
            else: st.success("Nenhuma anomalia aplicada.")

    with aba_evolutivo:
        if not dicionario_de_graficos_tela:
            st.info("Gráficos bloqueados. Selecione um período comparativo.")
        else:
            st.plotly_chart(dicionario_de_graficos_tela['fig1'], use_container_width=True)
            st.markdown("---")
            c_2, c_3 = st.columns(2)
            c_2.plotly_chart(dicionario_de_graficos_tela['fig2'], use_container_width=True)
            c_3.plotly_chart(dicionario_de_graficos_tela['fig3'], use_container_width=True)
            st.markdown("---")
            c_4, c_5 = st.columns(2)
            c_4.plotly_chart(dicionario_de_graficos_tela['fig4'], use_container_width=True)
            c_5.plotly_chart(dicionario_de_graficos_tela['fig5'], use_container_width=True)
            st.markdown("---")
            c_6, c_7 = st.columns(2)
            c_6.plotly_chart(dicionario_de_graficos_tela['fig6'], use_container_width=True)
            c_7.plotly_chart(dicionario_de_graficos_tela['fig7'], use_container_width=True)
            st.markdown("---")
            c_8, c_9 = st.columns(2)
            c_8.plotly_chart(dicionario_de_graficos_tela['fig8'], use_container_width=True)
            c_9.plotly_chart(dicionario_de_graficos_tela['fig9'], use_container_width=True)
            st.markdown("---")
            c_10, c_11 = st.columns(2)
            c_10.plotly_chart(dicionario_de_graficos_tela['fig10'], use_container_width=True)
            c_11.plotly_chart(dicionario_de_graficos_tela['fig11'], use_container_width=True)

    # === ABA 4: FORECASTING E DRE PROJETADA ===
    with aba_forecast:
        st.info("💡 Aqui o sistema separa a Estatística Pura (Meses Cheios Históricos) da Modelagem Financeira Avançada (DRE de Run-Rate com preenchimento de variáveis).")
        
        # 1. ESTATÍSTICA DE MESES CHEIOS
        st.subheader("1. Análise Estatística (Histórico Oficial)")
        omitir_ultimo = st.toggle("✂️ Omitir Último Mês da Análise (Usar se o mês atual estiver incompleto)")
        
        idx_max = df_historico.groupby(['Nome da Loja', 'Mês/Ano'])['Data Fim DT'].idxmax()
        df_meses_cheios = df_historico.loc[idx_max].copy()
        
        df_agrupado_mes = df_meses_cheios.groupby('Mês/Ano').agg({
            'Venda Total': 'sum', 'Margem Bruta Total': 'sum', 'Data Fim DT': 'max'
        }).reset_index().sort_values('Data Fim DT')
        
        if omitir_ultimo and len(df_agrupado_mes) > 1: df_agrupado_mes = df_agrupado_mes.iloc[:-1]
        df_agrupado_mes['Mês_Exibicao'] = df_agrupado_mes['Data Fim DT'].dt.strftime('%m/%Y')
        
        if len(df_agrupado_mes) < 2:
            st.warning("É necessário histórico de pelo menos 2 meses.")
        else:
            fig_meses = go.Figure()
            fig_meses.add_trace(go.Bar(x=df_agrupado_mes['Mês_Exibicao'], y=df_agrupado_mes['Venda Total'], name='Venda Total', text=df_agrupado_mes['Venda Total'].apply(lambda x: fmt_br(x)), textposition='auto', marker_color='#1f77b4'))
            fig_meses.add_trace(go.Bar(x=df_agrupado_mes['Mês_Exibicao'], y=df_agrupado_mes['Margem Bruta Total'], name='Margem Bruta', text=df_agrupado_mes['Margem Bruta Total'].apply(lambda x: fmt_br(x)), textposition='auto', marker_color='#00CC96'))
            fig_meses.update_layout(barmode='group', xaxis_title="Mês Oficial", yaxis_title="Reais (R$)")
            st.plotly_chart(fig_meses, use_container_width=True)
            
            if len(df_agrupado_mes) >= 3:
                y_vendas = df_agrupado_mes['Venda Total'].tolist()
                x_num = list(range(len(y_vendas)))
                slope, intercept, _, _, _ = linregress(x_num, y_vendas)
                
                x_futuro, y_futuro_reg = [], []
                ultima_data = df_agrupado_mes['Data Fim DT'].iloc[-1]
                for i in range(1, 3):
                    x_futuro.append((ultima_data + relativedelta(months=i)).strftime('%m/%Y'))
                    y_futuro_reg.append(intercept + slope * (len(y_vendas) - 1 + i))
                
                x_completo = df_agrupado_mes['Mês_Exibicao'].tolist() + x_futuro
                y_tendencia = [intercept + slope * i for i in x_num] + y_futuro_reg
                
                fig_forecast = go.Figure()
                fig_forecast.add_trace(go.Scatter(x=df_agrupado_mes['Mês_Exibicao'], y=y_vendas, mode='lines+markers+text', name='Realizado', line=dict(color='#1f77b4', width=3), text=[fmt_br(v) for v in y_vendas], textposition='top center'))
                fig_forecast.add_trace(go.Scatter(x=x_completo, y=y_tendencia, mode='lines', name='Regressão Linear', line=dict(color='#FF8C00', width=2, dash='dash')))
                fig_forecast.add_trace(go.Scatter(x=x_futuro, y=y_futuro_reg, mode='markers+text', name='Projeção', marker=dict(color='#FF8C00', size=12), text=[fmt_br(v) for v in y_futuro_reg], textposition='bottom center'))
                st.plotly_chart(fig_forecast, use_container_width=True)

        st.markdown("---")
        
        # 2. DRE GERENCIAL DE RUN-RATE (DRIVER BASED)
        st.subheader("2. Simulador DRE Projetada (Run-Rate)")
        st.caption(f"Aplicando ritmo atual ({periodo_selecionado}) e quebras do Último Trimestre.")
        
        # Lógica para encontrar os 3 meses do Último Trimestre
        mes_atual_str = dt_base.strftime('%m/%Y')
        ultimos_3_meses = [(dt_base - relativedelta(months=i)).strftime('%m/%Y') for i in range(1, 4)]
        df_trimestre = df_meses_cheios[df_meses_cheios['Mês/Ano'].isin(ultimos_3_meses)]
        
        # Extração dos Dados Básicos (Atuais e do Trimestre)
        dias_uteis_periodo = df_atual['Qtde Dias Uteis'].max()
        faturamento_atual = (df_atual['Venda Revenda'].sum() + df_atual['Venda Requisição'].sum()) - (df_atual['DESC VER'].sum() + df_atual['DESC REQ'].sum())
        cmv_req_atual = df_atual['CMV Requisicao Final'].sum()
        cmv_rev_atual = df_atual['CMV Revenda'].sum()
        
        fat_trimestre = (df_trimestre['Venda Revenda'].sum() + df_trimestre['Venda Requisição'].sum()) - (df_trimestre['DESC VER'].sum() + df_trimestre['DESC REQ'].sum())
        cmv_req_trimestre = df_trimestre['CMV Requisicao Final'].sum()
        cmv_rev_trimestre = df_trimestre['CMV Revenda'].sum()
        
        # Painel de Inputs Manuais (Porque os dados ainda não existem na base)
        with st.expander("⚙️ Preencher Variáveis Faltantes (Trimestre e DRE)", expanded=True):
            col1, col2, col3 = st.columns(3)
            with col1:
                st.markdown("**Variáveis do Trimestre**")
                csp_mani_tri = st.number_input("CSP Manipulação Último Tri (R$):", value=0.0)
                cmv_ind_tri = st.number_input("CMV Industrializado Último Tri (R$):", value=0.0)
                rec_total_tri = st.number_input("Recebimento Total Último Tri (R$):", value=0.0)
                dias_uteis_mes = st.number_input("Dias Úteis Totais deste Mês:", value=22, min_value=1)
            with col2:
                st.markdown("**% Despesas Variáveis (ROB)**")
                p_mkt_dig = st.number_input("% Marketing Digital:", value=2.0) / 100
                p_imp = st.number_input("% Impostos (PIS/COFINS/ISS/ICMS):", value=8.5) / 100
                p_postais = st.number_input("% Despesas Postais:", value=1.0) / 100
                p_comissao = st.number_input("% Comissão Vendas:", value=3.0) / 100
                p_cartao = st.number_input("% Taxa Cartão:", value=2.5) / 100
                p_mkt_parc = st.number_input("% Mkt Parceiros:", value=1.0) / 100
                p_dev = st.number_input("% Devoluções:", value=0.5) / 100
            with col3:
                st.markdown("**Despesas Fixas e Outros**")
                fixo_pessoal = st.number_input("Pessoal + Encargos + Terceiros (R$):", value=0.0)
                fixo_infra = st.number_input("Aluguel/Luz/Gerais/Transporte (R$):", value=0.0)
                fixo_outros = st.number_input("Mkt Sazonal/Bens/Tarifas (R$):", value=0.0)
                depreciacao = st.number_input("Depreciação (R$):", value=0.0)
                p_ir_csll = st.number_input("% IR e CSLL:", value=4.0) / 100
                rec_fin = st.number_input("Receita Financeira (R$):", value=0.0)
                desp_fin = st.number_input("Despesas Financeiras (R$):", value=0.0)
                p_juros_ant = st.number_input("% Juros Antecipação:", value=1.5) / 100

        if st.button("🚀 Calcular Forecast (DRE)", type="primary"):
            if dias_uteis_periodo == 0: st.error("Erro: Período Atual tem 0 Dias Úteis mapeados.")
            else:
                # O MOTOR DO FORECAST (RUN-RATE)
                fc_cmv_req = (cmv_req_atual / dias_uteis_periodo) * dias_uteis_mes
                fc_cmv_rev = (cmv_rev_atual / dias_uteis_periodo) * dias_uteis_mes
                fc_recebimento = (faturamento_atual / dias_uteis_periodo) * dias_uteis_mes
                
                dif_cmv_req = (csp_mani_tri / cmv_req_trimestre) - 1 if cmv_req_trimestre > 0 else 0
                dif_cmv_rev = (cmv_ind_tri / cmv_rev_trimestre) - 1 if cmv_rev_trimestre > 0 else 0
                dif_recebimento = (rec_total_tri / fat_trimestre) - 1 if fat_trimestre > 0 else 0
                
                # Montagem da DRE (Custos e Despesas são Negativos para a soma final bater)
                rob = (1 + dif_recebimento) * fc_recebimento
                cmv_mat = - (1 + dif_cmv_rev) * fc_cmv_rev
                csp_mat = - (1 + dif_cmv_req) * fc_cmv_req
                
                mkt_dig = - (rob * p_mkt_dig)
                impostos = - (rob * p_imp)
                postais = - (rob * p_postais)
                comissao = - (rob * p_comissao)
                cartao = - (rob * p_cartao)
                mkt_parc = - (rob * p_mkt_parc)
                dev = - (rob * p_dev)
                
                gasto_variavel = cmv_mat + csp_mat + mkt_dig + impostos + postais + comissao + cartao + mkt_parc + dev
                margem_contrib = rob + gasto_variavel
                
                gasto_fixo = - (fixo_pessoal + fixo_infra + fixo_outros)
                ebitda = margem_contrib + gasto_fixo
                
                ir_csll = - (rob * p_ir_csll)
                juros_ant = - (rob * p_juros_ant)
                
                lucro_liquido = ebitda - depreciacao + ir_csll + rec_fin - desp_fin + juros_ant
                markup = rob / abs(cmv_mat + csp_mat) if (cmv_mat + csp_mat) != 0 else 0
                
                # Montagem da Tabela Visual da DRE
                linhas_dre = [
                    {"Conta": "Receita Operacional Bruta (ROB)", "Valor": rob, "Dif % (Trimestre)": f"{dif_recebimento*100:.1f}%"},
                    {"Conta": "(-) CMV Materiais", "Valor": cmv_mat, "Dif % (Trimestre)": f"{dif_cmv_rev*100:.1f}%"},
                    {"Conta": "(-) CSP Materiais", "Valor": csp_mat, "Dif % (Trimestre)": f"{dif_cmv_req*100:.1f}%"},
                    {"Conta": "(-) Mkt Digital", "Valor": mkt_dig, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Impostos s/ Venda", "Valor": impostos, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Despesas Postais", "Valor": postais, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Comissão", "Valor": comissao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Taxa de Cartão", "Valor": cartao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Mkt Parceiros", "Valor": mkt_parc, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Devoluções", "Valor": dev, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) Gasto Variável Total", "Valor": gasto_variavel, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) MARGEM DE CONTRIBUIÇÃO", "Valor": margem_contrib, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Gasto Fixo Total", "Valor": gasto_fixo, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) EBITDA", "Valor": ebitda, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Depreciação", "Valor": -depreciacao, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) IR e CSLL", "Valor": ir_csll, "Dif % (Trimestre)": "-"},
                    {"Conta": "(+) Receita Financeira", "Valor": rec_fin, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Despesas Financeiras", "Valor": -desp_fin, "Dif % (Trimestre)": "-"},
                    {"Conta": "(-) Juros Antecipação", "Valor": juros_ant, "Dif % (Trimestre)": "-"},
                    {"Conta": "(=) LUCRO LÍQUIDO", "Valor": lucro_liquido, "Dif % (Trimestre)": "-"},
                    {"Conta": "📊 MARKUP GERAL (Multiplicador)", "Valor": markup, "Dif % (Trimestre)": "-"}
                ]
                
                df_dre = pd.DataFrame(linhas_dre)
                
                # Formatando a tabela
                def estilizador_dre(val):
                    if isinstance(val, float):
                        if val == markup: return f"{val:.2f}x"
                        return fmt_br(val)
                    return val
                
                df_dre['Valor Projetado'] = df_dre['Valor'].apply(estilizador_dre)
                st.markdown("### 📄 Demonstração de Resultado (Projeção)")
                st.dataframe(df_dre[['Conta', 'Valor Projetado', 'Dif % (Trimestre)']], use_container_width=True, hide_index=True)