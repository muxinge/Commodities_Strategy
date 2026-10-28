# ERCOT Power Demand Forecasting Model

A Python-based electricity demand forecasting model for the Electric Reliability Council of Texas (ERCOT). This project adapts the demand-modeling framework of [neelsomani/gas-model](https://github.com/neelsomani/gas-model), substituting California electricity demand data with ERCOT historical load observations.

The model uses historical hourly electricity demand, calendar-based feature engineering, and Ridge regression to forecast ERCOT system-wide electricity demand.

## 1. Project Objectives

The principal objectives are to:

- Develop a reproducible electricity demand forecasting component for ERCOT.
- Analyze historical hourly electricity consumption in Texas.
- Capture intraday and weekly electricity demand patterns.
- Predict hourly electricity demand for an out-of-sample evaluation period.
- Evaluate model performance using standard regression metrics.
- Establish a foundation for subsequent renewable generation and natural gas power-burn modeling.

## 2. Project Structure

```text
ercot-power-model/
│
├── data/
│   └── Native_Load_2025.xlsx
│
├── notebooks/
│   └── ercot_power_model.ipynb
│
├── output/
│   └── ercot_august_load_forecast.csv
│
├── requirements.txt
└── README.md
```

## 3. Data Source

Historical electricity demand data is obtained from the Electric Reliability Council of Texas (ERCOT).

**Data source:** [ERCOT Historical Load Data](https://www.ercot.com/gridinfo/load/load_hist)

**Dataset:** `Native_Load_2025.xlsx`

**Frequency:** Hourly

**Target variable:** ERCOT system-wide electricity demand (MW)

The dataset includes historical electricity demand across eight ERCOT weather zones:

- COAST
- EAST
- FWEST
- NORTH
- NCENT
- SOUTH
- SCENT
- WEST

The `ERCOT` column represents aggregate system demand and serves as the forecasting target.

## 4. Methodology

### Data Preprocessing

The model:

1. Imports historical ERCOT load observations from Excel.
2. Converts hour-ending timestamps into datetime objects.
3. Extracts calendar dates, hours, and days of the week.
4. Removes observations with missing timestamps or demand values.
5. Organizes observations chronologically.

### Feature Engineering

The model uses calendar-derived explanatory variables, including:

- Hour of day
- Day of week
- Weekend indicator
- Cyclical hour representations using sine and cosine transformations

These variables enable the model to capture recurring electricity demand patterns.

### Forecasting Model

The baseline forecasting algorithm is Ridge regression, which minimizes the objective:

\[
\min_{\beta_0,\boldsymbol{\beta}}
\sum_{i=1}^{n}
(y_i-\beta_0-\mathbf{x}_i^\top\boldsymbol{\beta})^2
+\alpha\|\boldsymbol{\beta}\|_2^2
\]

where:

- \(y_i\) represents observed electricity demand.
- \(\mathbf{x}_i\) represents the explanatory variables.
- \(\boldsymbol{\beta}\) represents regression coefficients.
- \(\alpha\) controls the strength of regularization.

The model uses a regularization parameter of `alpha=10.0`.

### Training and Evaluation

The historical observations are divided chronologically:

| Dataset | Period |
|---|---|
| Training | June 1 to July 31, 2025 |
| Testing | August 1 to August 31, 2025 |

This approach evaluates the model on observations outside its training period.

## 5. Installation

### Clone the Repository

```bash
git clone <your-repository-url>
cd ercot-power-model
```

Alternatively, download the project and navigate to its directory.

### Create a Virtual Environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

On Windows:

```bash
.venv\Scripts\activate
```

### Install Dependencies

```bash
pip install -r requirements.txt
```

## 6. Running the Model

Open the Jupyter Notebook:

```bash
jupyter lab notebooks/ercot_power_model.ipynb
```

Ensure that `Native_Load_2025.xlsx` is located in the `data/` directory.

Run the notebook cells sequentially.

The notebook performs data ingestion, feature engineering, model training, forecasting, performance evaluation, and visualization.

## 7. Model Evaluation

Forecast accuracy is evaluated using three regression metrics.

**Mean Absolute Error (MAE)**

\[
MAE = \frac{1}{n}\sum