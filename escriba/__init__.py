import os

# numpy reserva ~30 MB por cada hilo de cálculo al cargarse; Escriba no los necesita.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

__version__ = "1.0.0"
