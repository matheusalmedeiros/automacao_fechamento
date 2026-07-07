"""
Módulo Monitor (Automação Invisível)
Fica escutando a pasta raw/ e dispara o pipeline automaticamente quando novos arquivos chegam.
"""
import time
import subprocess
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from src.config import PATHS

class DisparadorPipeline(FileSystemEventHandler):
    def on_created(self, event):
        if event.src_path.upper().endswith('.TXT'):
            print(f"\n[!] Novo arquivo detectado: {event.src_path}")
            print("[!] Aguardando o arquivo terminar de copiar...")
            time.sleep(3) # Espera 3 segundos para garantir que o Windows copiou todo o arquivo
            print("[!] Iniciando o Pipeline de Dados automaticamente...\n")
            
            # Chama o main.py invisivelmente
            subprocess.run(["python", "main.py"])
            print("\n[✔] Pipeline finalizado! Painel atualizado na Web.")

if __name__ == "__main__":
    pasta_alvo = PATHS["RAW"]
    observador = Observer()
    observador.schedule(DisparadorPipeline(), path=pasta_alvo, recursive=False)
    observador.start()
    
    print("=====================================================")
    print(f"👁️ Monitor Ativo: Vigiando a pasta {pasta_alvo}")
    print("Arraste novos relatórios .TXT para a pasta para processar.")
    print("Pressione Ctrl+C nesta tela para desligar o monitor.")
    print("=====================================================")
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observador.stop()
    observador.join()