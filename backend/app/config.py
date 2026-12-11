"""Configuración del backend (capas 1-3 y 5). Todo se lee de variables de entorno con valores por defecto
pensados para desarrollo local; en docker-compose se sobreescriben."""
import os
from dataclasses import dataclass, field
from pathlib import Path

# Por defecto todo va a backend/datos, arranque desde donde se arranque (launch.json lo hace desde la raíz del
# proyecto y el README desde backend/: con rutas relativas al directorio actual salían dos bases distintas).
_DATOS = Path(__file__).resolve().parent.parent / 'datos'
_DEMO = Path(__file__).resolve().parents[2] / 'demo'


def _lista(valor: str) -> list[str]:
    return [v.strip() for v in valor.split(',') if v.strip()]


@dataclass(frozen=True)
class Config:
    # Capa 5 · persistencia. En producción: postgresql+psycopg://usuario:clave@db:5432/sistema
    database_url: str = os.environ.get('DATABASE_URL', f'sqlite:///{(_DATOS / "sistema.db").as_posix()}')
    # Carpeta donde se guardan originales, JPEG enviados a la Capa 4 y máscaras (un volumen en docker)
    almacen_dir: str = os.environ.get('ALMACEN_DIR', str(_DATOS / 'almacen'))
    # Capa 4 · servicio de análisis (capa4.api:app)
    capa4_url: str = os.environ.get('CAPA4_URL', 'http://127.0.0.1:8000')   # no 'localhost': en Windows prueba antes IPv6 y pierde ~2 s por llamada
    capa4_timeout_s: float = float(os.environ.get('CAPA4_TIMEOUT_S', '300'))
    # Límites del contrato de entrada de la Capa 4 (documento de integración)
    max_bytes: int = int(os.environ.get('MAX_BYTES', str(25 * 1024 * 1024)))
    max_lado: int = int(os.environ.get('MAX_LADO', '4000'))
    # Límite de lo que acepta la ingesta (antes de convertir): PDFs y PNG pueden pesar más que el JPEG final
    max_bytes_subida: int = int(os.environ.get('MAX_BYTES_SUBIDA', str(50 * 1024 * 1024)))
    # Capa 3 · preprocesamiento
    calidad_jpeg_conversion: int = 95          # PNG/PDF -> JPEG calidad 95 (especificación)
    pdf_dpi: int = int(os.environ.get('PDF_DPI', '200'))
    # Cola de análisis (worker dentro del backend)
    worker_activo: bool = os.environ.get('WORKER_ACTIVO', '1') == '1'
    worker_espera_s: float = float(os.environ.get('WORKER_ESPERA_S', '1.0'))
    max_intentos: int = int(os.environ.get('MAX_INTENTOS', '3'))
    # Lectura del texto de la boleta (OCR, en un hilo aparte) y consulta al emisor
    ocr_activo: bool = os.environ.get('OCR_ACTIVO', '1') == '1'
    ocr_hilos: int = int(os.environ.get('OCR_HILOS', '4'))
    # 'simulado': registro de ventas de las tiendas de la demo (lo escribe demo_tickets); 'desactivado': no se consulta.
    # La consulta real sería la de validez de comprobantes de SUNAT, que pide credenciales del contribuyente.
    emisor_modo: str = os.environ.get('EMISOR_MODO', 'simulado')
    emisor_registro: str = os.environ.get('EMISOR_REGISTRO', str(_DEMO / 'registro_emisor.json'))
    # Capa 6 · web
    cors_origenes: list[str] = field(default_factory=lambda: _lista(os.environ.get(
        'CORS_ORIGENES', 'http://localhost:5173,http://127.0.0.1:5173')))


config = Config()
