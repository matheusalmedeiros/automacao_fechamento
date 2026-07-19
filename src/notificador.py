"""
Módulo Notificador (Exportação e Comunicação) — LEGADO.

DEPRECADO: Use o envio de e-mail via SMTP em dashboard.py (enviar_email_executivo_html).
Este módulo permanece para integração Outlook COM em ambientes Windows legados.
Requer pywin32 (instalação opcional).
"""

import os
import win32com.client
from src.utils import configurar_logger

logger = configurar_logger("notificador")

def calcular_variacao_efetiva(atual: float, anterior: float) -> str:
    """
    Calcula a variação efetiva envelopada em bloco try/except 
    para prevenir erro de divisão por zero (#DIV/0!). 
    """
    try:
        if anterior == 0:
            raise ZeroDivisionError
        variacao = ((atual / anterior) - 1) * 100
        return f"{variacao:.2f}%"
    except ZeroDivisionError:
        return "-"

def distribuir_informe_diretoria(caminho_anexo: str, dados_mes_atual: float = 0.0, dados_mes_anterior: float = 0.0) -> None:
    """
    Monta o HTML, anexa os relatórios e executa o .Display() no Outlook local. 
    """
    logger.info("Iniciando preparação do informe executivo via integração COM (Outlook).")
    
    try:
        # Inicia a instância COM do Outlook [cite: 3, 29]
        outlook = win32com.client.Dispatch("Outlook.Application")
        email = outlook.CreateItem(0)
        
        email.Subject = "Fechamento de Resultados - Farmácia Eficácia"
        
        variacao = calcular_variacao_efetiva(dados_mes_atual, dados_mes_anterior)
        
        # Estrutura HTML com CSS Inline (tabelas, cabeçalhos em #F2F2F2, Calibri 14px) [cite: 31]
        corpo_html = f"""
        <html>
        <head>
            <style>
                body {{ font-family: Calibri, sans-serif; font-size: 14px; }}
                table {{ border-collapse: collapse; width: 80%; margin-bottom: 20px; }}
                th, td {{ border: 1px solid #dddddd; text-align: left; padding: 8px; }}
                th {{ background-color: #F2F2F2; }}
            </style>
        </head>
        <body>
            <p>Prezados,</p>
            <p>Segue a consolidação financeira automatizada para análise.</p>
            
            <p><i>Observação: Sempre a semana mais antiga primeiro</i></p> <h3>Tabela de Receita e Descontos Consolidados</h3> <table>
                <tr>
                    <th>Receita Mês Anterior</th>
                    <th>Receita Mês Atual</th>
                    <th>Variação Efetiva</th>
                </tr>
                <tr>
                    <td>R$ {dados_mes_anterior:,.2f}</td>
                    <td>R$ {dados_mes_atual:,.2f}</td>
                    <td>{variacao}</td>
                </tr>
            </table>
            
            <h3>Tabela de Fórmulas</h3> <table>
                <tr><th>Métrica</th><th>Fórmula Aplicada pelo Sistema</th></tr>
                <tr><td>CMV Final</td><td>Valor Compra (Bruto) - Dedução CMV ANA</td></tr>
            </table>
            
            <h3>Tabela de Taxa de Desconto</h3> <table>
                <tr><th>Filial Matriz</th><th>Taxa (%)</th></tr>
                <tr><td>Consolidada</td><td>(Dados em Construção)</td></tr>
            </table>
            
            <br>
            <p>Atenciosamente,</p>
            <p><b>Matheus Almeida de Medeiros - Analista de Sistemas e TI | Farmácia Eficácia</b></p> </body>
        </html>
        """
        
        email.HTMLBody = corpo_html
        
        # Anexa o arquivo .xlsx gerado pelo processador.py [cite: 35]
        if caminho_anexo and os.path.exists(caminho_anexo):
            email.Attachments.Add(os.path.abspath(caminho_anexo))
            logger.info(f"Planilha anexada com sucesso: {caminho_anexo}")
        else:
            logger.warning("Alerta: O caminho do anexo é inválido ou o arquivo não foi gerado.")
        
        # Método Display garante validação humana visual antes do envio final [cite: 36]
        email.Display()
        logger.info("E-mail renderizado com sucesso no Outlook. Aguardando validação do usuário.")
        
    except Exception as e:
        logger.error(f"Falha de integração com o cliente de e-mail: {e}")
        raise