import urllib.parse
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.ext.automap import automap_base
from sqlalchemy.orm import sessionmaker, Session
from jose import jwt, JWTError

SECRET, ALGO = "MACLE_ISEN_2026", "HS256"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

params = urllib.parse.quote_plus("DRIVER={ODBC Driver 17 for SQL Server};SERVER=DESKTOP-627TVKL;DATABASE=Isen;Trusted_Connection=yes;")
engine = create_engine(f"mssql+pyodbc:///?odbc_connect={params}")
SessionLocal = sessionmaker(bind=engine)

Base = automap_base()
Base.prepare(autoload_with=engine)

Utilisateur = None
for name, cls in Base.classes.items():
    if name.lower() == "utilisateur":
        Utilisateur = cls
        break

app = FastAPI(title="API ISEN - Gestion CRUD Admin")

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

@app.post("/token", tags=["Sécurité"])
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    if Utilisateur is None:
        raise HTTPException(status_code=500, detail="Table 'Utilisateur' introuvable dans la base")

    user = db.query(Utilisateur).filter(Utilisateur.Nom == form_data.username).first()
    
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Nom d'utilisateur incorrect (Vérifiez la table SQL)",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_role = getattr(user, 'role', None)
    access_token = jwt.encode({"sub": str(user.Nom), "role": user_role}, SECRET, algorithm=ALGO)
    
    return {"access_token": access_token, "token_type": "bearer"}

def verify_token(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET, algorithms=[ALGO])
        if payload.get("sub") is None:
            raise HTTPException(status_code=401, detail="Token invalide")
        return payload
    except JWTError:
        raise HTTPException(status_code=401, detail="Session expirée ou Token erroné")

def add_routes(path: str, model):
    pk_columns = list(inspect(model).primary_key)
    pk_name = pk_columns[0].name if pk_columns else "id"

    @app.get(f"/{path}", tags=[path])
    def read_all(db: Session = Depends(get_db), auth=Depends(verify_token)):
        items = db.query(model).all()
        result = []
        for item in items:
            dict_item = {c.key: getattr(item, c.key) for c in inspect(item).mapper.column_attrs}
            result.append(dict_item)
        return result

    @app.post(f"/{path}", tags=[path])
    def create_one(data: dict, db: Session = Depends(get_db), auth=Depends(verify_token)):
        if auth.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Accès refusé : réservé aux administrateurs")
        try:
            obj = model(**data)
            db.add(obj)
            db.commit()
            db.refresh(obj)
            return obj
        except Exception as e:
            db.rollback()
            raise HTTPException(status_code=400, detail=f"Erreur SQL : {str(e)}")

    # --- NOUVELLE ROUTE : UPDATE (PUT) ---
    @app.put(f"/{path}/{{item_id}}", tags=[path])
    def update_one(item_id: int, data: dict, db: Session = Depends(get_db), auth=Depends(verify_token)):
        if auth.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Accès refusé : réservé aux administrateurs")
        
        obj = db.query(model).filter(getattr(model, pk_name) == item_id).first()
        if not obj:
            raise HTTPException(status_code=404, detail="Élément introuvable")
        
        try:
            for key, value in data.items():
                if hasattr(obj, key):
                    setattr(obj, key, value)
            db.commit()
            db.refresh(obj)
            return obj
        except Exception as e:
            db.rollback()
            raise HTTPException(status_code=400, detail=f"Erreur lors de la mise à jour : {str(e)}")

    # --- NOUVELLE ROUTE : DELETE ---
    @app.delete(f"/{path}/{{item_id}}", tags=[path])
    def delete_one(item_id: int, db: Session = Depends(get_db), auth=Depends(verify_token)):
        if auth.get("role") != "admin":
            raise HTTPException(status_code=403, detail="Accès refusé : réservé aux administrateurs")
        
        obj = db.query(model).filter(getattr(model, pk_name) == item_id).first()
        if not obj:
            raise HTTPException(status_code=404, detail="Élément introuvable")
        
        try:
            db.delete(obj)
            db.commit()
            return {"detail": f"ID {item_id} supprimé avec succès de la table {path}"}
        except Exception as e:
            db.rollback()
            raise HTTPException(status_code=400, detail=f"Erreur lors de la suppression : {str(e)}")

for table_name, model_class in Base.classes.items():
    add_routes(table_name.lower(), model_class)