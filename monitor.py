"""
Módulo Monitor (Automação Invisível)
Fica escutando a pasta raw/ e dispara o pipeline automaticamente quando novos arquivos chegam.
"""
import subprocess
import sys
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from src.config import PATHS
from src.utils import configurar_logger

logger = configurar_logger("monitor")

EXTENSOES_MONITORADAS = (".txt", ".xls", ".xlsx")
DEBOUNCE_SEGUNDOS = 5


class DisparadorPipeline(FileSystemEventHandler):
    def __init__(self) -> None:
        super().__init__()
        self._timer: threading.Timer | None = None
        self._lock = threading.Lock()
        self._base_dir = Path(__file__).resolve().parent

    def _extensao_valida(self, caminho: str) -> bool:
        return caminho.lower().endswith(EXTENSOES_MONITORADAS)

    def on_created(self, event) -> None:
        if event.is_directory or not self._extensao_valida(event.src_path):
            return
        self._agendar_execucao(event.src_path)

    def on_modified(self, event) -> None:
        if event.is_directory or not self._extensao_valida(event.src_path):
            return
        self._agendar_execucao(event.src_path)

    def _agendar_execucao(self, caminho: str) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(DEBOUNCE_SEGUNDOS, self._executar_pipeline, args=(caminho,))
            self._timer.start()

    def _executar_pipeline(self, caminho: str) -> None:
        logger.info(f"Novo arquivo detectado: {caminho}")
        logger.info("Iniciando pipeline ETL (modo headless)...")
        resultado = subprocess.run(
            [sys.executable, str(self._base_dir / "main.py"), "--no-dashboard"],
            cwd=str(self._base_dir),
        )
        if resultado.returncode == 0:
            logger.info("Pipeline finalizado com sucesso.")
        else:
            logger.error(f"Pipeline finalizado com erro (código {resultado.returncode}).")


if __name__ == "__main__":
    pasta_alvo = PATHS["RAW"]
    observador = Observer()
    observador.schedule(DisparadorPipeline(), path=pasta_alvo, recursive=False)
    observador.start()

    print("=" * 53)
    print(f"Monitor Ativo: Vigiando a pasta {pasta_alvo}")
    print("Arraste relatórios .TXT ou .xls/.xlsx para processar automaticamente.")
    print("Pressione Ctrl+C nesta tela para desligar o monitor.")
    print("=" * 53)

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        observador.stop()
    observador.join()
