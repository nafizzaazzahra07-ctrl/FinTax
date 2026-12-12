# Scope & Algorithm / Lingkup & Algoritma

## 1. Scope / Lingkup

### IN (MVP, 48h)
- Upload bank-statement CSV (date, description, amount, CR/DB) / unggah CSV mutasi
- Choose PTKP status (TK/0..TK/3, K/0..K/3) and profession / pilih status PTKP & profesi
- Classify each row: TAXABLE_INCOME, NON_TAXABLE, DEDUCTIBLE_EXPENSE, PERSONAL_EXPENSE, FOREIGN_CURRENCY_REVIEW
- Each row has label + reason + confidence + source (rule / ai / human)
- Low confidence (< 0.7) -> human review queue / antrean review manusia
- Two modes: NPPN and bookkeeping + side-by-side comparison / dua mode + perbandingan
- Tax credit input (withholding slips / bukti potong) / input kredit pajak
- Run timeline + tool-call inspector + run history (the "agent, not chatbot" proof)
- Export CSV/Excel with rules version + timestamp / ekspor dengan versi aturan + waktu

### OUT (say it honestly in the pitch / jujur di pitch)
- Official filing to Coretax, e-filing integration / lapor resmi ke Coretax
- PPN (VAT), PPh Final UMKM 0.5%, K/I (combined spouse income)
- Multi-year or multi-income-source optimisation / optimasi multi-tahun
- Real bank integration (CSV only) / integrasi bank asli
- Automatic FX rates (flag + manual rate input only) / kurs otomatis

### Stretch (only if time) / Bonus
- Sandcovery sandbox, Wellknown registration (adapter pattern, see below)
- What-if slider (expenses vs mode) / simulasi "bagaimana jika"

## 2. Algorithm / Alur Algoritma

```
INPUT: csv, ptkp_status, profession, region_group, tax_credit
1. INGEST     parse CSV -> normalize columns (date, desc, amount:int, type) ; reject bad rows with reason
2. RULE PASS  for each row: classify_transaction_rules()
                 conf >= 0.7  -> accept (source=rule)
                 else         -> queue for AI
3. AI PASS    batch queued rows to Gemini with structured JSON output
                 {label, confidence, reason}; validate against enum
                 conf < 0.7   -> status=NEEDS_REVIEW (human-in-the-loop)
4. REVIEW     user edits labels in the table -> source=human, re-run step 5
5. AGGREGATE  (deterministic Python, NOT LLM)
                 gross    = sum(TAXABLE_INCOME)
                 expenses = sum(DEDUCTIBLE_EXPENSE)
                 FOREIGN rows excluded until user supplies an official rate
6. TAX        compare_modes(gross, expenses, ptkp_status, profession, ...)
                 NPPN:  neto = gross x norma
                 BOOK:  neto = gross - expenses
                 PKP = max(neto - PTKP, 0) floored to thousand
                 tax = Pasal 17 layers ; payable = tax - credit
7. EXPLAIN    steps[] + brackets[] returned by the engine feed the UI inspector
8. EXPORT     rows + summary + rules_version + timestamp -> CSV/XLSX
9. LOG        every step -> runs/<id>.json (status, duration, tool input/output)
```

Key design rule: the LLM never sees a tax number it could alter. It only emits labels; numbers come from the MCP tools.
Aturan desain: LLM tidak pernah mengubah angka pajak; ia hanya memberi label, angka dari tool MCP.

## 3. Sponsor integrations via adapter / Integrasi sponsor lewat adapter
Define `SandboxRunner` (interface: `run(script, files) -> outputs`) with two implementations:
`LocalRunner` (subprocess, works today) and `SandcoveryRunner` (fill in after reading their SDK docs).
Pipeline depends only on the interface, so the demo works even if the SDK misbehaves.

## 4. UI sketch (Streamlit) / Sketsa UI
- Sidebar: Run history (list, reopen, compare)
- Main, tab 1 "Run": upload + settings -> live Timeline cards (Ingest > Classify > MCP calc > Export), each expandable to JSON
- Tab 2 "Review": transactions table (label, reason, confidence, source badge); yellow = needs review, editable
- Tab 3 "Result": metric cards (Gross, Neto, PTKP, PKP, Tax) + NPPN vs Bookkeeping comparison + Download
- Footer: rules version + "Estimate only, not tax advice"
Streamlit: use `st.status()` for timeline steps, `st.data_editor` for review, `st.session_state` for history.

## 5. References / Referensi (check the year / cek tahunnya)
- DJP, PER-17/PJ/2015 NPPN + annexes: https://pajak.go.id/id/peraturan-direktur-jenderal-pajak-nomor-17pj2015
- DJP Coretaxpedia, pekerjaan bebas: https://pajak.go.id/id/coretaxpedia/penghasilan-dari-pekerjaan-bebas
- DJP, Kewajiban perpajakan freelancer: https://www.pajak.go.id/id/artikel/kewajiban-perpajakan-freelancer
- DJP, Panduan pemberitahuan NPPN (v2026-03-13): https://pajak.go.id/sites/default/files/2026-03/Pemberitahuan%20Penggunaan%20Norma%20Penghitungan%20Penghasilan%20Neto%20(NPPN)%20v20260313_0.pdf
- DJP, Pekerja bebas & PPh final: https://www.pajak.go.id/en/node/120065
- PTKP/tarif 2026 (secondary, Pajakku): https://pajakku.com/artikel/pembayaran-dan-pelaporan-pajak-berapa-ptkp-orang-pribadi-di-2026
- Secondary (norma examples, 2021): https://www.gadjian.com/blog/2021/06/11/cara-menghitung-tarif-pajak-freelance/
- TODO: confirm PTKP table (PMK-101/PMK.010/2016) and PKP rounding rule on jdih.kemenkeu.go.id
