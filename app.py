from flask import Flask, render_template, request, redirect, make_response
import sqlite3
import pandas as pd
import plotly.express as px
import csv
import io
from datetime import date

app = Flask(__name__)


# Database Connection
def get_db():
    conn = sqlite3.connect('budget.db')
    conn.row_factory = sqlite3.Row
    return conn


# Create Database
def create_table():
    conn = get_db()

    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT,
            category TEXT,
            amount REAL,
            date TEXT
        )
    """)

    columns = [
        row['name']
        for row in conn.execute("PRAGMA table_info(transactions)")
    ]

    if 'date' not in columns:
        conn.execute("ALTER TABLE transactions ADD COLUMN date TEXT")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS budget (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            monthly_limit REAL
        )
    """)

    conn.commit()
    conn.close()


create_table()


# Home Page
@app.route('/')
def home():
    conn = get_db()

    search = request.args.get('search', '')
    filter_type = request.args.get('filter', 'All')
    start_date = request.args.get('start_date', '')
    end_date = request.args.get('end_date', '')

    query = "SELECT * FROM transactions WHERE 1=1"
    params = []

    if filter_type in ['Income', 'Expense']:
        query += " AND type = ?"
        params.append(filter_type)

    if search:
        query += " AND category LIKE ?"
        params.append('%' + search + '%')

    if start_date:
        query += """ AND date(
            substr(date, 7, 4) || '-' ||
            substr(date, 4, 2) || '-' ||
            substr(date, 1, 2)
        ) >= date(?) """
        params.append(start_date)

    if end_date:
        query += """ AND date(
            substr(date, 7, 4) || '-' ||
            substr(date, 4, 2) || '-' ||
            substr(date, 1, 2)
        ) <= date(?) """
        params.append(end_date)

    query += " ORDER BY id DESC"
    transactions = conn.execute(query, params).fetchall()

    # Get All Transactions for Dashboard and Charts
    all_transactions = conn.execute(
        "SELECT * FROM transactions"
    ).fetchall()

    df = pd.DataFrame([dict(row) for row in all_transactions])

    # Calculate Income and Expense
    if not df.empty:
        total_income = df[df['type'] == 'Income']['amount'].sum()
        total_expense = df[df['type'] == 'Expense']['amount'].sum()
    else:
        total_income = 0
        total_expense = 0

    balance = total_income - total_expense

    # Expense Pie Chart
    expense_data = df[df['type'] == 'Expense'] if not df.empty else df

    if not expense_data.empty:
        fig = px.pie(
            expense_data,
            values='amount',
            names='category',
            title='Expense Distribution'
        )
        chart = fig.to_html(full_html=False)
    else:
        chart = "<p>No expenses available yet.</p>"
    # Category-wise Expense Analysis
    category_chart = ""

    if not expense_data.empty:

        category_data = expense_data.groupby(
            'category',
            as_index=False
        )['amount'].sum()

        fig = px.bar(
            category_data,
            x='category',
            y='amount',
            title='Category-wise Expense Analysis',
            labels={
                'category': 'Category',
                'amount': 'Total Expense (₹)'
            },
            text='amount'
        )

        category_chart = fig.to_html(full_html=False)

    else:
        category_chart = "<p>No category expenses available yet.</p>"
    # Monthly Income and Expense Chart
    monthly_chart = ""

    if not df.empty:
        chart_data = df.dropna(subset=['date']).copy()

        chart_data['month'] = pd.to_datetime(
            chart_data['date'],
            format='%d-%m-%Y',
            errors='coerce'
        ).dt.to_period('M').astype(str)

        chart_data = chart_data[chart_data['month'] != 'NaT']

        if not chart_data.empty:
            monthly_totals = chart_data.groupby(
                ['month', 'type'], as_index=False
            )['amount'].sum()

            fig = px.bar(
                monthly_totals,
                x='month',
                y='amount',
                color='type',
                barmode='group',
                title='Monthly Income and Expense'
            )
            monthly_chart = fig.to_html(full_html=False)

    # Monthly Expense Summary
    monthly_expenses = conn.execute("""
        SELECT
            substr(date, 4, 2) AS month,
            substr(date, 7, 4) AS year,
            SUM(amount) AS total
        FROM transactions
        WHERE type = 'Expense' AND date IS NOT NULL
        GROUP BY year, month
        ORDER BY year, month
    """).fetchall()

    # Get Monthly Budget
    budget = conn.execute(
        "SELECT monthly_limit FROM budget LIMIT 1"
    ).fetchone()

    monthly_limit = budget['monthly_limit'] if budget else None

    # Current Month Expense
    current_month = date.today().strftime("%m-%Y")

    current_month_expense = conn.execute("""
        SELECT COALESCE(SUM(amount), 0)
        FROM transactions
        WHERE type = 'Expense'
        AND substr(date, 4, 7) = ?
    """, (current_month,)).fetchone()[0]

    # Remaining Budget
    if monthly_limit is not None:
        remaining_budget = monthly_limit - current_month_expense
    else:
        remaining_budget = 0

    conn.close()

    return render_template(
        'index.html',
        income=total_income,
        expense=total_expense,
        balance=balance,
        transactions=transactions,
        chart=chart,
        category_chart=category_chart,
        monthly_chart=monthly_chart,
        monthly_expenses=monthly_expenses,
        filter_type=filter_type,
        search=search,
        start_date=start_date,
        end_date=end_date,
        monthly_limit=monthly_limit,
        current_month_expense=current_month_expense,
        remaining_budget=remaining_budget
    )


# Set Monthly Budget
@app.route('/set_budget', methods=['POST'])
def set_budget():
    monthly_limit = float(request.form['monthly_limit'])

    if monthly_limit <= 0:
        return redirect('/')

    conn = get_db()

    existing = conn.execute(
        "SELECT id FROM budget LIMIT 1"
    ).fetchone()

    if existing:
        conn.execute(
            "UPDATE budget SET monthly_limit = ? WHERE id = ?",
            (monthly_limit, existing['id'])
        )
    else:
        conn.execute(
            "INSERT INTO budget (monthly_limit) VALUES (?)",
            (monthly_limit,)
        )

    conn.commit()
    conn.close()
    return redirect('/')


# Add Transaction
@app.route('/add', methods=['POST'])
def add():
    amount = float(request.form['amount'])
    category = request.form['category']
    transaction_type = request.form['type']

    selected_date = request.form['date']

    formatted_date = date.fromisoformat(
        selected_date
    ).strftime("%d-%m-%Y")

    conn = get_db()

    conn.execute("""
        INSERT INTO transactions (type, category, amount, date)
        VALUES (?, ?, ?, ?)
    """, (transaction_type, category, amount, formatted_date))

    conn.commit()
    conn.close()

    return redirect('/')
# Edit Transaction
@app.route('/edit/<int:id>')
def edit(id):
    conn = get_db()

    transaction = conn.execute(
        "SELECT * FROM transactions WHERE id = ?",
        (id,)
    ).fetchone()

    conn.close()

    if transaction is None:
        return redirect('/')

    return render_template('edit.html', transaction=transaction)
# Update Transaction
@app.route('/update/<int:id>', methods=['POST'])
def update(id):

    amount = float(request.form['amount'])
    category = request.form['category']
    transaction_type = request.form['type']

    selected_date = request.form['date']

    formatted_date = date.fromisoformat(selected_date).strftime("%d-%m-%Y")

    conn = get_db()

    conn.execute("""
        UPDATE transactions
        SET type = ?, category = ?, amount = ?, date = ?
        WHERE id = ?
    """, (transaction_type, category, amount, formatted_date, id))

    conn.commit()
    conn.close()

    return redirect('/')
# Download Transaction Report
@app.route('/download')
def download():
    conn = get_db()

    transactions = conn.execute(
        "SELECT * FROM transactions ORDER BY id DESC"
    ).fetchall()

    conn.close()

    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow(['ID', 'Type', 'Category', 'Amount', 'Date'])

    for row in transactions:
        writer.writerow([
            row['id'],
            row['type'],
            row['category'],
            row['amount'],
            row['date']
        ])

    response = make_response(output.getvalue())
    response.headers["Content-Disposition"] = (
        "attachment; filename=transactions.csv"
    )
    response.headers["Content-Type"] = "text/csv"

    return response


# Run Application
if __name__ == '__main__':
    app.run(debug=True)