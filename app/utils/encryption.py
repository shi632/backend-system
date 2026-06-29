"""
Encryption utilities for salary data using DEK/KEK envelope encryption.

This module provides:
- KEK management (references to external KMS)
- DEK generation and wrapping/unwrapping
- Field-level encryption/decryption using AES-256-GCM

Supported KMS providers:
- AWS KMS (recommended for production)
- Local encryption (for development only - NOT secure for production)

Environment variables:
- SALARY_KEK_ID: AWS KMS key alias/ARN/ID (e.g. 'alias/salary-encryption-key-dev')
  (also accepts AWS_KMS_KEY_ID for backward compatibility)
- AWS_REGION: AWS region (e.g. 'ap-south-1')
- AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY: AWS credentials (or use IAM role)
- ENCRYPTION_MODE: 'kms' or 'local' (auto-detected: 'kms' if SALARY_KEK_ID is set, else 'local')
- LOCAL_KEK_BASE64: Base64-encoded 32-byte key (used only in 'local' mode for dev)
"""
import base64
import os
from typing import Tuple

from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


# Environment configuration
# KEK identifier: prefer SALARY_KEK_ID, fall back to AWS_KMS_KEY_ID
AWS_KMS_KEY_ID = os.getenv("SALARY_KEK_ID") or os.getenv("AWS_KMS_KEY_ID", "")
AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")
LOCAL_KEK_BASE64 = os.getenv("LOCAL_KEK_BASE64", "")

# Auto-detect mode: use KMS if a KEK identifier is configured, else local (dev only)
ENCRYPTION_MODE = os.getenv(
    "ENCRYPTION_MODE",
    "kms" if AWS_KMS_KEY_ID else "local",
)


class EncryptionService:
    """
    Encryption service using envelope encryption pattern.
    
    Flow:
    1. Generate a random DEK (32 bytes) for each salary record
    2. Wrap DEK using KEK (from KMS or local)
    3. Encrypt salary fields using DEK with AES-256-GCM
    4. Store: wrapped_dek + encrypted_fields
    
    Decryption flow:
    1. Unwrap DEK using KEK
    2. Decrypt fields using DEK
    """
    
    def __init__(self):
        self.mode = ENCRYPTION_MODE
        self.kek_key_id = None
        
        if self.mode == "kms":
            # AWS KMS mode
            try:
                import boto3
                self.kms_client = boto3.client("kms", region_name=AWS_REGION)
                self.kek_key_id = AWS_KMS_KEY_ID
                if not self.kek_key_id:
                    raise ValueError(
                        "SALARY_KEK_ID (or AWS_KMS_KEY_ID) is required when ENCRYPTION_MODE='kms'"
                    )
            except ImportError:
                raise ImportError("boto3 is required for KMS mode. Install with: pip install boto3")
        elif self.mode == "local":
            # Local encryption mode (development only)
            if LOCAL_KEK_BASE64:
                self.local_kek = base64.b64decode(LOCAL_KEK_BASE64)
                if len(self.local_kek) != 32:
                    raise ValueError("LOCAL_KEK_BASE64 must decode to exactly 32 bytes")
            else:
                # Generate a random KEK if not provided (WARNING: not persistent across restarts)
                self.local_kek = AESGCM.generate_key(bit_length=256)
                print("WARNING: Using ephemeral KEK. Data will be unrecoverable after restart.")
            
            self.kek_key_id = "local-dev-kek-v1"
        else:
            raise ValueError(f"Invalid ENCRYPTION_MODE: {self.mode}. Must be 'kms' or 'local'")
    
    def generate_dek(self) -> bytes:
        """Generate a new 256-bit DEK"""
        return AESGCM.generate_key(bit_length=256)
    
    def wrap_dek(self, dek: bytes) -> bytes:
        """
        Wrap (encrypt) a DEK using the KEK.
        
        Args:
            dek: 32-byte plaintext DEK
            
        Returns:
            Wrapped (encrypted) DEK as bytes
        """
        if self.mode == "kms":
            # Use AWS KMS to encrypt the DEK
            response = self.kms_client.encrypt(
                KeyId=self.kek_key_id,
                Plaintext=dek
            )
            return response["CiphertextBlob"]
        else:
            # Local mode: encrypt DEK using local KEK with AES-GCM
            aesgcm = AESGCM(self.local_kek)
            nonce = os.urandom(12)  # 96-bit nonce for GCM
            ciphertext = aesgcm.encrypt(nonce, dek, None)
            # Return nonce + ciphertext (nonce needed for decryption)
            return nonce + ciphertext
    
    def unwrap_dek(self, wrapped_dek: bytes) -> bytes:
        """
        Unwrap (decrypt) a DEK using the KEK.
        
        Args:
            wrapped_dek: Encrypted DEK
            
        Returns:
            Plaintext DEK (32 bytes)
        """
        if self.mode == "kms":
            # Use AWS KMS to decrypt the DEK
            response = self.kms_client.decrypt(
                CiphertextBlob=wrapped_dek,
                KeyId=self.kek_key_id,
            )
            return response["Plaintext"]
        else:
            # Local mode: decrypt using local KEK
            nonce = wrapped_dek[:12]
            ciphertext = wrapped_dek[12:]
            aesgcm = AESGCM(self.local_kek)
            return aesgcm.decrypt(nonce, ciphertext, None)
    
    def encrypt_field(self, plaintext: str, dek: bytes) -> bytes:
        """
        Encrypt a single field using the DEK.
        
        Args:
            plaintext: String value to encrypt (e.g., "50000.00")
            dek: 32-byte DEK
            
        Returns:
            Encrypted bytes (nonce + ciphertext + auth_tag)
        """
        aesgcm = AESGCM(dek)
        nonce = os.urandom(12)  # 96-bit nonce
        plaintext_bytes = plaintext.encode('utf-8')
        ciphertext = aesgcm.encrypt(nonce, plaintext_bytes, None)
        # Return nonce + ciphertext (includes auth tag)
        return nonce + ciphertext
    
    def decrypt_field(self, ciphertext: bytes, dek: bytes) -> str:
        """
        Decrypt a single field using the DEK.
        
        Args:
            ciphertext: Encrypted bytes (nonce + ciphertext + tag)
            dek: 32-byte DEK
            
        Returns:
            Decrypted string value
        """
        nonce = ciphertext[:12]
        encrypted_data = ciphertext[12:]
        aesgcm = AESGCM(dek)
        plaintext_bytes = aesgcm.decrypt(nonce, encrypted_data, None)
        return plaintext_bytes.decode('utf-8')
    
    def get_kek_key_id(self) -> str:
        """Get the current KEK key identifier"""
        return self.kek_key_id
    
    def encrypt_salary_record(
        self,
        base_salary: float,
        hra: float,
        da: float,
        special_allowance: float,
        pf_deduction: float,
        tds: float,
    ) -> Tuple[str, bytes, dict]:
        """
        Encrypt all salary fields for one record.
        
        Args:
            base_salary: Base salary amount
            hra: HRA amount
            da: DA amount
            special_allowance: Special allowance amount
            pf_deduction: PF deduction amount
            tds: TDS amount
            
        Returns:
            Tuple of:
            - kek_key_id (str): KEK identifier for this record
            - dek_wrapped (bytes): Wrapped DEK
            - encrypted_fields (dict): Dict with encrypted field values as bytes
        """
        # Generate and wrap a new DEK for this record
        dek = self.generate_dek()
        dek_wrapped = self.wrap_dek(dek)
        
        # Encrypt each field
        encrypted_fields = {
            "base_salary_enc": self.encrypt_field(str(base_salary), dek),
            "hra_enc": self.encrypt_field(str(hra), dek),
            "da_enc": self.encrypt_field(str(da), dek),
            "special_allowance_enc": self.encrypt_field(str(special_allowance), dek),
            "pf_deduction_enc": self.encrypt_field(str(pf_deduction), dek),
            "tds_enc": self.encrypt_field(str(tds), dek),
        }
        
        return self.get_kek_key_id(), dek_wrapped, encrypted_fields
    
    def decrypt_salary_record(
        self,
        dek_wrapped: bytes,
        base_salary_enc: bytes,
        hra_enc: bytes,
        da_enc: bytes,
        special_allowance_enc: bytes,
        pf_deduction_enc: bytes,
        tds_enc: bytes,
    ) -> dict:
        """
        Decrypt all salary fields for one record.
        
        Args:
            dek_wrapped: Wrapped DEK for this record
            base_salary_enc: Encrypted base salary
            hra_enc: Encrypted HRA
            da_enc: Encrypted DA
            special_allowance_enc: Encrypted special allowance
            pf_deduction_enc: Encrypted PF deduction
            tds_enc: Encrypted TDS
            
        Returns:
            Dict with decrypted float values
        """
        # Unwrap the DEK
        dek = self.unwrap_dek(dek_wrapped)
        
        # Decrypt each field and convert back to float
        return {
            "base_salary": float(self.decrypt_field(base_salary_enc, dek)),
            "hra": float(self.decrypt_field(hra_enc, dek)),
            "da": float(self.decrypt_field(da_enc, dek)),
            "special_allowance": float(self.decrypt_field(special_allowance_enc, dek)),
            "pf_deduction": float(self.decrypt_field(pf_deduction_enc, dek)),
            "tds": float(self.decrypt_field(tds_enc, dek)),
        }


# Singleton instance
_encryption_service = None


def get_encryption_service() -> EncryptionService:
    """Get or create the encryption service singleton"""
    global _encryption_service
    if _encryption_service is None:
        _encryption_service = EncryptionService()
    return _encryption_service
