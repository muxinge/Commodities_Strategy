BLOOMBERG PULL PACK - 370 workbooks + ticker check
All files: one Excel per contract, same layout and _xll.BDH formula as your NGK25 template.
Open each on the Bloomberg PC, let it fill (Bloomberg tab > Refresh Workbook if blank), then paste as values.
Start date 1/1/2000 for monthly contracts (Bloomberg returns from each contract's first traded day).
Columns: PX_ASK, PX_BID, PX_LAST (your existing order). Daily series: PX_LAST only, 1/1/2021 to today.

0_Ticker_check.xlsx   Open first. A ticker that shows a NAME is valid.

TABLE A - destination basis, delivery months Jan 2022 - Dec 2027
  A1_HSC_basis_Amerex            72  BHSCM {code} AMRX Index   same source as BWAHM
  A2_HSC_basis_FairValue         72  FBHSM {code} Index        Bloomberg Fair Value
  A3_Katy_basis_FairValue        72  FBKTM {code} Index        Bloomberg Fair Value
  A4_Waha_basis_FairValue        72  FBWAM {code} Index        Waha leg for the Fair Value hubs
TABLE B - Henry Hub backfill
  B_HenryHub_backfill            47  NG{code} COMB Comdty      F22-Z24, F25-J25, M27-Z27
TABLE C - Waha basis (Amerex) backfill
  C_Waha_basis_Amerex_backfill   31  BWAHM {code} AMRX Index   F22-Z23, M27-Z27
TABLE D - settlement index
  D_Waha_settlement_index         1  TICKER NOT FOUND YET: type it into B1 (search "Inside FERC Waha")
TABLE E - WTI Midland
  E_WTI_Midland                   1  USCRWTIM Index
OPTIONAL - realized daily series (not forwards)
  Optional_realized_daily         2  NGTXAGDU GNXF Index (Agua Dulce spot), .NGBSSCAL G Index (SoCal Border daily basis)

NOT IN THIS PACK (no monthly forward ticker found yet)
  SoCal Border monthly basis, El Paso San Juan monthly basis, Agua Dulce monthly basis, Table D ticker.
