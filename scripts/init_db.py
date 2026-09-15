#Skrypt  do ręcznej inicjalizacji bazy danych.
from src.db.db_manager import DBManager

def main() -> None:
    #  instancja menedżera
    db = DBManager()
    # tworzenie bazy
    db.init_database()
    
    print("Sukces: Baza danych została poprawnie wygenerowana!")

if __name__ == "__main__":
    main()