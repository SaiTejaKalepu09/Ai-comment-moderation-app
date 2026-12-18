import mysql.connector
from mysql.connector import Error

def get_connection():
    try:
        con = mysql.connector.connect(
            host="127.0.0.1",
            user="your_username",
            password="your_password",
            database="your_database"
        )
        return con
    except Error as e:
        print("Error while connecting to MySQL:", e)
        return None