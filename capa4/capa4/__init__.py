"""Capa 4 · núcleo de análisis (v1): FFDN oficial afinada + contexto como re-puntuación + veredicto calibrado.
Los módulos de los cuadernos se importan con nombres planos (core_data, core_modules, ...); por eso se añade esta carpeta al path."""
import os, sys
_here = os.path.dirname(os.path.abspath(__file__))
if _here not in sys.path: sys.path.insert(0, _here)
from .pipeline import Capa4, analizar_documento  # noqa: E402,F401
__version__ = '1.0.0'
