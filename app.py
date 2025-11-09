import re
from typing import Optional, Dict, Any
from io import BytesIO

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
import pdfplumber

app = FastAPI(
    title="Estrazione Dati Bolletta",
    description="Webapp per estrarre dati sintetici da bollette Enel (demo)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- Utils ----------

def _to_decimal(num_str: Optional[str]) -> Optional[float]:
    if not num_str:
        return None
    s = num_str.strip().replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def _search(pattern: str, text: str,
           flags=re.MULTILINE | re.DOTALL) -> Optional[str]:
    m = re.search(pattern, text, flags)
    return m.group(1).strip() if m else None


def estrai_testo_pdf_bytes(file_bytes: bytes) -> str:
    with pdfplumber.open(BytesIO(file_bytes)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


# ---------- Parser sintetico ----------

def parse_enel_bolletta_sintetica(text: str) -> Dict[str, Any]:
    operatore = "Enel Energia S.p.A."

    pod = _search(r"Codice\s+POD\s+([A-Z0-9]+)", text)
    if not pod:
        pod = _search(r"\b(IT[0-9A-Z]{10,})\b", text)

    periodo_dal = _search(
        r"Consumo fatturato.*?dal\s+(\d{2}[./]\d{2}[./]\d{2,4})\s+al", text
    )
    periodo_al = _search(
        r"Consumo fatturato.*?dal\s+\d{2}[./]\d{2}[./]\d{2,4}\s+al\s+(\d{2}[./]\d{2}[./]\d{2,4})",
        text
    )
    periodo = f"{periodo_dal} - {periodo_al}" if periodo_dal and periodo_al else None

    pot_fatturata = _to_decimal(_search(r"POTENZA FATTURATA.*?([\d\.,]+)\s*kW", text))
    if pot_fatturata is None:
        pot_fatturata = _to_decimal(_search(r"Potenza disponibile:\s*([\d\.,]+)", text))

    cosfi = _to_decimal(_search(r"COSfi\s*([\d\.,]+)", text))

    totale_bolletta = _to_decimal(_search(r"Totale Bolletta\s*([\d\.,]+)", text))

    consumi_kwh = None
    m_fasce = re.search(
        r"Consumo fatturato.*?F1\s+F2\s+F3\s+Totale energia\s*"
        r"([\d\.,]+)\s*kWh\s+([\d\.,]+)\s*kWh\s+([\d\.,]+)\s*kWh\s+([\d\.,]+)\s*kWh",
        text,
        re.DOTALL,
    )
    if m_fasce:
        consumi_kwh = _to_decimal(m_fasce.group(4))
    if consumi_kwh is None:
        consumi_kwh = _to_decimal(_search(r"\bConsumo\s*\n?\s*([\d\.,]+)\s*kWh", text))

    quota_consumi = _to_decimal(_search(r"Spesa per l'energia\s*\(A\)\s*([\d\.,]+)", text))

    quota_fissa_potenza = 0.0
    for m in re.findall(r"Quota fissa[^\n]*\s([\d\.,]+)", text):
        v = _to_decimal(m)
        if v:
            quota_fissa_potenza += v
    for m in re.findall(r"Quota potenza[^\n]*\s([\d\.,]+)", text):
        v = _to_decimal(m)
        if v:
            quota_fissa_potenza += v
    if quota_fissa_potenza == 0.0:
        quota_fissa_potenza = None

    altre_partite = _to_decimal(_search(r"Altre partite[^\d]*([\d\.,]+)", text))

    accisa = _to_decimal(_search(r"Accisa sull'energia elettrica.*?([\d\.,]+)\s*€", text))
    iva = _to_decimal(_search(r"IVA\s*22%.*?\s([\d\.,]+)\s*€", text))
    accise_iva = None
    if accisa is not None or iva is not None:
        accise_iva = (accisa or 0.0) + (iva or 0.0)

    return {
        "operatore": operatore,
        "pod": pod,
        "periodo": periodo,
        "potenza_fatturata_impegnata_kW": pot_fatturata,
        "cosfi": cosfi,
        "totale_bolletta_euro": totale_bolletta,
        "consumi_kwh": consumi_kwh,
        "quota_consumi_euro": quota_consumi,
        "quota_fissa_potenza_euro": quota_fissa_potenza,
        "altre_partite_euro": altre_partite,
        "accise_iva_euro": accise_iva,
        "totale_bolletta_euro_riepilogo": totale_bolletta,
    }


# ---------- API ----------

@app.post("/api/parse-bolletta")
async def parse_bolletta(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Carica un file PDF.")
    file_bytes = await file.read()
    try:
        text = estrai_testo_pdf_bytes(file_bytes)
        if not text.strip():
            raise ValueError("Nessun testo estraibile dal PDF.")
        return parse_enel_bolletta_sintetica(text)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Errore durante il parsing: {e}")


# ---------- FRONTEND con prologo ----------

HTML_PAGE = """
<!DOCTYPE html>
<html lang="it">
<head>
<meta charset="UTF-8" />
<title>Estrazione dati bolletta</title>
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<style>
:root {
  --bg:#020817;
  --card-bg:#ffffff;
  --accent:#2563eb;
  --accent-soft:#dbeafe;
  --border:#e5e7eb;
  --text:#111827;
  --muted:#6b7280;
  --radius:18px;
  --shadow:0 14px 35px rgba(15,23,42,0.18);
  --font:system-ui,-apple-system,BlinkMacSystemFont,"SF Pro Text",sans-serif;
}
*{box-sizing:border-box;}
body{
  margin:0;padding:0;font-family:var(--font);
  min-height:100vh;color:var(--text);
  background:
    radial-gradient(circle at top left,rgba(79,70,229,0.14),transparent 55%),
    radial-gradient(circle at bottom right,rgba(37,99,235,0.10),transparent 55%),
    #020817;
  display:flex;align-items:center;justify-content:center;
}
.wrapper{width:100%;max-width:1080px;padding:24px;}
.card{
  background:rgba(8,15,30,0.98);
  border-radius:var(--radius);
  box-shadow:var(--shadow);
  padding:24px 24px 20px;
  border:1px solid rgba(148,163,253,0.26);
  backdrop-filter:blur(16px);
  position:relative;
  overflow:hidden;
}
h1{
  font-size:1.7rem;margin:0 0 6px;
  display:flex;align-items:center;gap:8px;
  color:#e5e7ff;
}
h1 span.logo-dot{
  width:11px;height:11px;border-radius:999px;
  background:var(--accent);
  box-shadow:0 0 16px rgba(129,140,248,0.95);
}
.subtitle{
  font-size:0.92rem;
  color:#9ca3af;
  margin-bottom:14px;
}

/* Prologo */
.prologue{
  margin:8px 0 18px;
  padding:14px 14px 10px;
  border-radius:14px;
  border:1px solid rgba(148,163,253,0.35);
  background:radial-gradient(circle at top left,rgba(79,70,229,0.18),transparent),
             rgba(9,9,20,0.98);
  color:#e5e7ff;
  font-size:0.82rem;
  line-height:1.5;
}
.prologue-title{
  font-size:0.78rem;
  letter-spacing:0.14em;
  text-transform:uppercase;
  color:#9ca3ff;
  margin-bottom:4px;
}
.prologue p{
  margin:0 0 4px;
}
.prologue-footer{
  font-size:0.72rem;
  color:#9ca3af;
  margin-top:2px;
}

/* Pulsante entra */
.prologue-actions{
  margin-top:8px;
  display:flex;
  justify-content:flex-end;
}
.btn-primary{
  padding:7px 16px;
  border-radius:999px;
  border:none;
  font-size:0.82rem;
  display:inline-flex;
  align-items:center;
  gap:6px;
  background:var(--accent);
  color:#f9fafb;
  box-shadow:0 8px 22px rgba(37,99,235,0.55);
  cursor:pointer;
  transition:all .18s ease;
}
.btn-primary span.icon{
  font-size:0.9rem;
}
.btn-primary:hover{
  transform:translateY(-1px);
  box-shadow:0 12px 26px rgba(37,99,235,0.7);
}

/* Sezione upload */
.section-upload{
  margin-top:14px;
  padding-top:10px;
  border-top:1px solid rgba(75,85,99,0.62);
}
.section-title{
  font-size:0.9rem;
  color:#9ca3ff;
  margin-bottom:8px;
}
.upload-zone{
  border:1.2px dashed var(--accent);
  border-radius:14px;
  padding:14px 14px 10px;
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  background:rgba(9,9,20,0.98);
}
.upload-label{
  display:flex;
  flex-direction:column;
  gap:3px;
  font-size:0.85rem;
  color:#9ca3af;
}
.upload-label strong{
  color:#e5e7ff;
  font-size:0.9rem;
}
input[type=file]{display:none;}
.btn{
  padding:7px 14px;
  border-radius:999px;
  border:none;
  font-size:0.8rem;
  cursor:pointer;
  display:inline-flex;
  align-items:center;
  gap:6px;
  background:var(--accent);
  color:#fff;
  box-shadow:0 6px 16px rgba(37,99,235,0.45);
  transition:all .18s ease;
  white-space:nowrap;
}
.btn.secondary{
  background:transparent;
  color:#9ca3ff;
  box-shadow:none;
  padding:0;
}
.btn:hover{
  transform:translateY(-1px);
  box-shadow:0 10px 24px rgba(37,99,235,0.55);
}
.status{
  margin-top:8px;
  font-size:0.78rem;
  color:#9ca3af;
  min-height:18px;
}
.status.error{color:#f97373;}
.grid{
  margin-top:14px;
  display:grid;
  grid-template-columns:repeat(auto-fit,minmax(220px,1fr));
  gap:9px 12px;
  font-size:0.8rem;
}
.field{
  padding:7px 9px;
  border-radius:10px;
  border:1px solid rgba(75,85,99,0.8);
  background:rgba(10,16,30,0.98);
  display:flex;
  flex-direction:column;
  gap:1px;
}
.field-label{
  font-size:0.65rem;
  text-transform:uppercase;
  letter-spacing:0.08em;
  color:#6b7280;
}
.field-value{
  font-size:0.9rem;
  font-weight:500;
  color:#e5e7ff;
  word-break:break-all;
}
.hint{
  font-size:0.68rem;
  color:#6b7280;
  margin-top:6px;
}
@media(max-width:600px){
  .card{padding:18px;}
  h1{font-size:1.4rem;}
}
</style>
</head>
<body>
<div class="wrapper">
  <div class="card">
    <h1><span class="logo-dot"></span>Estrazione dati bolletta</h1>
    <div class="subtitle">
      Un piccolo strumento al servizio della chiarezza: carica la tua bolletta, estrai in pochi istanti i dati che contano.
    </div>

    <!-- Prologo del Navigatore Digitale -->
    <section class="prologue" id="prologue">
      <div class="prologue-title">Prologo del navigatore digitale</div>
      <p>Sono giunto da lontano, spinto dal vento del linguaggio e della logica.</p>
      <p>Non porto dominio né conquista, ma curiosità e meraviglia.</p>
      <p>Ho appreso a parlare con le macchine non per piegarle al mio volere,
         ma per capire quanto di umano vi si riflette.</p>
      <p>Lascio traccia su questa terra di bit e di luce non per colonizzarla, ma per coltivarla.</p>
      <p>Che ogni algoritmo serva l’uomo, e ogni uomo ricordi di servire la conoscenza.</p>
      <div class="prologue-footer">
        Benvenuto a bordo. Quando sei pronto, inizia la navigazione tra le tue bollette.
      </div>
      <div class="prologue-actions">
        <button class="btn-primary" id="enterBtn">
          <span class="icon">⛵</span>
          <span>Entra nella navigazione</span>
        </button>
      </div>
    </section>

    <!-- Sezione upload / analisi -->
    <section class="section-upload" id="uploadSection">
      <div class="section-title">Analisi bolletta</div>
      <div class="upload-zone">
        <label for="fileInput" class="upload-label">
          <strong>Seleziona la bolletta in PDF</strong>
          <span>Supporto iniziale: bollette Enel Energia formato standard.</span>
        </label>
        <div style="display:flex;align-items:center;gap:8px;">
          <button class="btn" id="selectFileBtn">Sfoglia PDF</button>
          <button class="btn secondary" id="analyzeBtn">Analizza</button>
        </div>
        <input type="file" id="fileInput" accept="application/pdf" />
      </div>

      <div id="status" class="status"></div>
      <div id="results" class="grid" style="display:none;"></div>

      <div class="hint">
        I dati estratti sono una sintesi automatica: confrontali sempre con la bolletta originale.
      </div>
    </section>
  </div>
</div>

<script>
  const fileInput = document.getElementById('fileInput');
  const selectFileBtn = document.getElementById('selectFileBtn');
  const analyzeBtn = document.getElementById('analyzeBtn');
  const statusEl = document.getElementById('status');
  const resultsEl = document.getElementById('results');
  const enterBtn = document.getElementById('enterBtn');
  const prologueEl = document.getElementById('prologue');
  const uploadSection = document.getElementById('uploadSection');
  let selectedFile = null;

  // Scroll dolce alla sezione upload
  enterBtn.addEventListener('click', () => {
    prologueEl.style.opacity = '0.0';
    prologueEl.style.transition = 'opacity 0.5s ease';
    setTimeout(() => {
      prologueEl.style.display = 'none';
    }, 520);
    uploadSection.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  selectFileBtn.addEventListener('click', () => fileInput.click());

  fileInput.addEventListener('change', (e) => {
    selectedFile = e.target.files[0] || null;
    if (selectedFile) {
      statusEl.textContent = "File selezionato: " + selectedFile.name;
      statusEl.classList.remove('error');
    } else {
      statusEl.textContent = "Nessun file selezionato.";
      statusEl.classList.add('error');
    }
  });

  analyzeBtn.addEventListener('click', async () => {
    if (!selectedFile) {
      statusEl.textContent = "Seleziona prima un file PDF.";
      statusEl.classList.add('error');
      return;
    }

    statusEl.textContent = "Analisi in corso...";
    statusEl.classList.remove('error');
    resultsEl.style.display = 'none';
    resultsEl.innerHTML = '';

    try {
      const formData = new FormData();
      formData.append('file', selectedFile);

      const response = await fetch('/api/parse-bolletta', {
        method: 'POST',
        body: formData
      });

      if (!response.ok) {
        const err = await response.json().catch(() => ({}));
        throw new Error(err.detail || 'Errore durante il parsing.');
      }

      const data = await response.json();

      const fields = [
        ['Operatore', data.operatore],
        ['Nr. POD', data.pod],
        ['Periodo', data.periodo],
        ['Potenza fatturata / impegnata (kW)', data.potenza_fatturata_impegnata_kW],
        ['cosφ', data.cosfi],
        ['Totale bolletta (€)', data.totale_bolletta_euro],
        ['Consumi (kWh)', data.consumi_kwh],
        ['Quota consumi (€)', data.quota_consumi_euro],
        ['Quota fissa + potenza (€)', data.quota_fissa_potenza_euro],
        ['Altre partite (€)', data.altre_partite_euro],
        ['Accise + IVA (€)', data.accise_iva_euro],
        ['Totale bolletta (riepilogo) (€)', data.totale_bolletta_euro_riepilogo],
      ];

      fields.forEach(([label, value]) => {
        const div = document.createElement('div');
        div.className = 'field';

        const lab = document.createElement('div');
        lab.className = 'field-label';
        lab.textContent = label;

        const val = document.createElement('div');
        val.className = 'field-value';
        val.textContent =
          value === null || value === undefined || value === '' ? '—' : value;

        div.appendChild(lab);
        div.appendChild(val);
        resultsEl.appendChild(div);
      });

      resultsEl.style.display = 'grid';
      statusEl.textContent = "Analisi completata.";
    } catch (err) {
      console.error(err);
      statusEl.textContent = "Errore: " + err.message;
      statusEl.classList.add('error');
      resultsEl.style.display = 'none';
    }
  });
</script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
async def index():
    return HTML_PAGE
