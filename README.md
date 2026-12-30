# Village Milk Collection & Payment System

A Flask web application for managing village dairies, farmer accounts, milk deliveries, payment statements, and payment history. It uses MySQL for data storage and provides separate workflows for secretaries, operators, and farmers.

## Features

- Role-based login and dashboards for secretaries, operators, and farmers
- Dairy and operator management
- Farmer registration, profile management, and account deactivation
- Morning and evening milk delivery records, including fat-based rate and amount calculations
- Daily collection reports
- Payment statement generation, review, and finalization
- Advance, payment, passbook, and payment-history views
- Secretary reports with PDF and Excel exports
- Email OTP and password-reset flows using Brevo SMTP

## Technology

- Python and Flask
- Flask-Login and Werkzeug
- MySQL with MySQL Connector/Python
- Jinja templates
- ReportLab for PDF exports
- OpenPyXL for Excel exports
- Python Dotenv for optional SMTP configuration

## Project files

```text
app.py                    Flask application and routes
config.py                 MySQL connection settings
database.py               MySQL connection helper
village_milk_system.sql   Database schema
migrations/               Additional SQL migration scripts
requirements.txt          Python dependency list
setup_first_account.py    Create the first secretary account
setup_operator.py         Create an operator account
setup_farmer.py           Create a farmer account and profile
test_db.py                Check the MySQL connection
templates/                Jinja templates
static/                   Static assets
```

## Requirements

- Python 3.9 or later
- MySQL Server
- MySQL Workbench or the MySQL command-line client
- A Brevo SMTP account if you need email OTP or password-reset functionality

## Setup on Windows

### 1. Open the project and create a virtual environment

```powershell
cd "D:\my projects\Village Milk Collection & Payment System"
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

If PowerShell prevents environment activation, run this in the current PowerShell session and try again:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1
```

### 2. Install dependencies

Install the packages listed in `requirements.txt`:

```powershell
python -m pip install -r requirements.txt
```

### 3. Create and configure the database

In MySQL Workbench, open and execute `village_milk_system.sql`. Alternatively, run this from Command Prompt in the project directory:

```cmd
mysql -u root -p < village_milk_system.sql
```

Configure the MySQL host, username, password, and database name using `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, and `MYSQL_DATABASE` environment variables (or a local `.env` file). The SQL script creates the `village_milk_system` database.

For local development, create a `.env` file in the project root:

```dotenv
MYSQL_HOST=localhost
MYSQL_PORT=3306
MYSQL_USER=YOUR_MYSQL_USER
MYSQL_PASSWORD=YOUR_MYSQL_PASSWORD
MYSQL_DATABASE=village_milk_system
FLASK_SECRET_KEY=YOUR_RANDOM_SECRET
```

Check the connection from the activated virtual environment:

```powershell
python test_db.py
```

### 4. Configure email (optional)

Create a `.env` file in the project root for Brevo SMTP. Keep real credentials out of source control:

```dotenv
BREVO_SMTP_SERVER=smtp-relay.brevo.com
BREVO_SMTP_PORT=587
BREVO_SMTP_LOGIN=YOUR_BREVO_LOGIN
BREVO_SMTP_KEY=YOUR_BREVO_SMTP_KEY
BREVO_SENDER_EMAIL=YOUR_VERIFIED_SENDER_EMAIL
```

Email-based OTP and password-reset features require valid SMTP credentials. The application can be started without configuring email, but those email flows will not be available.

### 5. Create accounts

Create the initial secretary account:

```powershell
python setup_first_account.py
```

The other setup scripts can create operator and farmer accounts:

```powershell
python setup_operator.py
python setup_farmer.py
```

The scripts prompt for credentials. Usernames must contain letters only, and passwords must be at least eight characters long. The farmer setup script also prompts for the farmer's name, village, and phone number.

### 6. Run the application

```powershell
python app.py
```

Open [http://127.0.0.1:5000/](http://127.0.0.1:5000/) in a browser. The built-in Flask server runs with debug mode enabled; use a production WSGI server and disable debug mode before deployment.

## Typical workflow

1. A secretary signs in, creates dairies, and manages operator accounts.
2. Operators register farmers, whose displayed farmer numbers start at 1 within each dairy, and record morning or evening deliveries.
3. Farmers sign in to review their milk records and payment information.
4. Authorized staff generate, review, and finalize payment statements and record payments.
5. Secretaries review dairy reports, inspect date- and shift-specific dairy collection records, and export reports as PDF or Excel files.

Farmer numbers are unique within a dairy; the internal `farmer_id` remains globally unique for existing foreign-key relationships. Statements use `STMT-<statement_id>` references and recorded transactions use `PAY-<payment_id>` references. Statement generation rejects date ranges that overlap another statement for the same farmer.

For an existing database, apply `migrations/dairy_farmer_numbers.sql` before running the updated application. It assigns stable per-dairy numbers to existing farmers and adds a unique `(dairy_id, dairy_farmer_no)` key.

## Main route groups

| Area | Example routes |
| --- | --- |
| Login and account recovery | `/`, `/operator-login`, `/farmer-login`, `/secretary-login`, `/farmer/forgot-password`, `/operator-forgot-password` |
| Secretary | `/secretary`, `/secretary/dairies`, `/secretary/dairy/<dairy_id>/collection-report`, `/create-dairy-operator`, `/secretary-reports` |
| Operator | `/operator`, `/add-farmer`, `/view-farmers`, `/record-delivery`, `/daily-report` |
| Farmer | `/farmer`, `/my-milk-records`, `/my-payment-statements`, `/my-passbook`, `/my-payment-history` |
| Payments and reports | `/generate-payment-statements`, `/review-payment-statements`, `/record-farmer-payment`, `/export-secretary-report-pdf`, `/export-secretary-report-excel` |

## Security and deployment notes

- Set `FLASK_SECRET_KEY` to a securely generated secret before deployment.
- Keep database and SMTP credentials private; do not commit real credentials.
- Do not use Flask's debug server for production.
- Back up the MySQL database and review SQL migrations before applying schema changes to a live system.

## Deploy to Vercel

The included `vercel.json` deploys the Flask app through `api/index.py`. Import this project into Vercel or deploy it with the Vercel CLI from the project root.

Before deploying, use a hosted MySQL database that accepts connections from Vercel and load `village_milk_system.sql` and any required migrations into it. Add these environment variables in the Vercel project settings for every environment you deploy:

- `FLASK_SECRET_KEY`: a long, random secret (for example, generate one with `python -c "import secrets; print(secrets.token_hex(32))"`).
- `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD`, and `MYSQL_DATABASE`: the hosted MySQL connection details. Set `MYSQL_PORT` too if the provider uses a non-default port.
- `BREVO_SMTP_SERVER`, `BREVO_SMTP_PORT`, `BREVO_SMTP_LOGIN`, `BREVO_SMTP_KEY`, and `BREVO_SENDER_EMAIL` if using email OTP or password resets.

Vercel does not provide persistent local file storage, so keep application data in the hosted MySQL database, not on the deployed filesystem. After configuring the variables, redeploy so the function starts with the new settings.

## License

No license file is currently included. Add an appropriate license before distributing the project.
#   v i l l a g e - m i l k - c o l l e c t i o n - s y s t e m  
 #   v i l l a g e - m i l k - c o l l e c t i o n - s y s t e m  
 