"""Local application configuration; never log credentials."""
import os
from pathlib import Path
os.environ["OMP_NUM_THREADS"] = "2"
os.environ["OPENBLAS_NUM_THREADS"] = "2"
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')
DATA_DIR = ROOT / 'data'
DB_PATH = DATA_DIR / 'cases.db'
