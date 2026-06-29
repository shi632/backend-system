# Firebase Notification Workflow & Token Encryption Guide

---

## 1. Overview

This document describes the end-to-end process for securely handling and sending Firebase notifications in the WFMS backend.
It covers:
- Firebase Admin SDK setup
- AES key generation and management
- Token encryption/decryption
- API integration for storing tokens
- Sending notifications to employees

---

## 2. Firebase Admin SDK Setup

- Go to [Firebase Console](https://console.firebase.google.com/).
- Select your project.
- Navigate to **Project Settings > Service Accounts**.
- Click **Generate new private key** under Firebase Admin SDK.
- Download the JSON file and add it to your backend project.
- Initialize Firebase in your code using this file.

---

## 3. AES Key Generation & Management

- Generate a 256-bit AES key using Python:
  ```
  from cryptography.hazmat.primitives.ciphers.aead import AESGCM
  key = AESGCM.generate_key(bit_length=256)
  print(key.hex())
  ```
- Store the output (64-character hex string) in your `.env` file as:
  ```
  AES_KEY=your_64_character_hex_key
  ```
- Never commit this key to source control.
- The backend loads this key from the environment for encryption and decryption.

---

## 4. Token Encryption & Decryption

- When a notification token is received from a client app, it is encrypted using AES-GCM before storing in the database.
- The encrypted token is stored as a hex string.
- When sending a notification, the token is decrypted back to its original value before being sent to Firebase.

---

## 5. Notification Token API Flow

- The API receives a request with `employee_id`, `token`, and `device_type`.
- The token is validated to ensure it is a non-empty string.
- The token is encrypted and stored in the `notification_tokens` table.
- If a token for the employee and device type already exists:
  - If the encrypted value matches, no update is performed.
  - If different, the token is updated.
- If no token exists, a new record is created.

---

## 6. Sending Notifications

- When an event (e.g., attendance check-in) occurs, the backend queries the `notification_tokens` table for the employee.
- Each token is decrypted using the AES key.
- The decrypted token is passed to the Firebase Admin SDK to send a push notification.
- The notification includes a title, body, and optional data payload.

---

## 7. Security Practices

- The AES key is kept secret and loaded from environment variables.
- Tokens are only decrypted when needed for sending notifications.
- All API calls should use HTTPS.
- Access to notification token endpoints should be restricted to authenticated users.

---

## 8. Troubleshooting

- If notifications are not sent:
  - Check that the decrypted token matches the original FCM token from the device.
  - Ensure the AES key in `.env` matches the one used for encryption.
  - Verify Firebase Admin SDK is initialized with the correct service account.
  - Check for errors in backend logs.

---

## 9. References

- [Firebase Admin SDK Setup](https://firebase.google.com/docs/admin/setup)
- [cryptography AESGCM Docs](https://cryptography.io/en/latest/hazmat/primitives/symmetric-encryption/#aesgcm)
- [FastAPI Documentation](https://fastapi.tiangolo.com/)
- [Pydantic Documentation](https://docs.pydantic.dev/latest/)

---

**This document should be followed by all developers working on notification and token security in the WFMS backend.**
