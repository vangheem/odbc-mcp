#!/usr/bin/env python3
import sqlite3
import os

def create_sample_database():
    db_path = "sample_data.db"
    
    if os.path.exists(db_path):
        os.remove(db_path)
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    cursor.execute('''
        CREATE TABLE customers (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT,
            created_date TEXT
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE orders (
            id INTEGER PRIMARY KEY,
            customer_id INTEGER,
            product_name TEXT,
            quantity INTEGER,
            price DECIMAL(10,2),
            order_date TEXT,
            FOREIGN KEY (customer_id) REFERENCES customers (id)
        )
    ''')
    
    customers_data = [
        (1, 'John Doe', 'john@example.com', '2024-01-15'),
        (2, 'Jane Smith', 'jane@example.com', '2024-02-20'),
        (3, 'Bob Johnson', 'bob@example.com', '2024-03-10'),
        (4, 'Alice Brown', 'alice@example.com', '2024-03-25'),
        (5, 'Charlie Wilson', 'charlie@example.com', '2024-04-05')
    ]
    
    cursor.executemany('INSERT INTO customers VALUES (?, ?, ?, ?)', customers_data)
    
    orders_data = [
        (1, 1, 'Widget A', 2, 25.99, '2024-01-20'),
        (2, 1, 'Widget B', 1, 45.00, '2024-02-01'),
        (3, 2, 'Gadget X', 3, 15.50, '2024-02-25'),
        (4, 3, 'Tool Y', 1, 89.99, '2024-03-15'),
        (5, 2, 'Device Z', 2, 120.00, '2024-03-20'),
        (6, 4, 'Widget A', 1, 25.99, '2024-04-01'),
        (7, 5, 'Gadget X', 4, 15.50, '2024-04-10')
    ]
    
    cursor.executemany('INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)', orders_data)
    
    conn.commit()
    conn.close()
    
    print(f"Sample database created: {db_path}")
    print("Tables: customers, orders")
    print("Use this connection string in .env:")
    print(f"CONNECTION_STRING=Driver={{SQLite3}};Database={os.path.abspath(db_path)};")

if __name__ == "__main__":
    create_sample_database()