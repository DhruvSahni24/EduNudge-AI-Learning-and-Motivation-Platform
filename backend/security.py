# In backend/security.py

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
import httpx
import os
import json

from config import settings
import crud
from database import SessionLocal
import models

# Firebase Web API Key (from environment or config)
FIREBASE_API_KEY = os.getenv("FIREBASE_API_KEY", "AIzaSyCaVqgvFOJBwv_-ZCwHpldDE7vzJsZotSw")
FIREBASE_PROJECT_ID = os.getenv("FIREBASE_PROJECT_ID", "edunudge1-eb3dd")
# Use Firebase REST API v1 for token verification (more reliable)
FIREBASE_VERIFY_URL = f"https://identitytoolkit.googleapis.com/v1/accounts:lookup?key={FIREBASE_API_KEY}"

# HTTP Bearer token scheme
security = HTTPBearer(auto_error=False)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

async def verify_firebase_token(token: str) -> dict:
    """Verify Firebase ID token using Firebase REST API"""
    try:
        # Use Firebase REST API v1 to verify token
        async with httpx.AsyncClient() as client:
            response = await client.post(
                FIREBASE_VERIFY_URL,
                json={"idToken": token},
                timeout=10.0
            )
            
            if response.status_code != 200:
                try:
                    error_data = response.json()
                    error_msg = error_data.get("error", {}).get("message", "Invalid token")
                except:
                    error_msg = f"HTTP {response.status_code}: {response.text[:100]}"
                
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Invalid authentication token: {error_msg}",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            
            data = response.json()
            if "users" not in data or len(data["users"]) == 0:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Token verification failed: No user data returned",
                    headers={"WWW-Authenticate": "Bearer"},
                )
            
            user_data = data["users"][0]
            return {
                "uid": user_data.get("localId"),
                "email": user_data.get("email"),
                "emailVerified": user_data.get("emailVerified", False),
            }
    except HTTPException:
        raise
    except httpx.HTTPError as e:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Authentication service unavailable: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Could not validate token: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )

async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
) -> models.User:
    """Get current user from Firebase token"""
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    token = credentials.credentials
    
    try:
        # Verify Firebase token
        decoded_token = await verify_firebase_token(token)
        
        email = decoded_token.get('email')
        
        if not email:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token does not contain email",
                headers={"WWW-Authenticate": "Bearer"},
            )
        
        # Get or create user in database
        user = crud.get_user_by_email(db, email=email)
        if not user:
            # Create user if doesn't exist (Firebase user but not in our DB)
            from schemas.user import UserCreate
            user_data = UserCreate(email=email, password="")  # No password needed for Firebase
            user = crud.create_user(db=db, user=user_data)
        
        return user
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Could not validate credentials: {str(e)}",
            headers={"WWW-Authenticate": "Bearer"},
        )
