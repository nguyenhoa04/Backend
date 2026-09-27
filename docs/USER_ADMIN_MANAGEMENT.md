# User and Admin Management

Customers, operators, and administrators share the existing `users` table.
Access is controlled by `role` and `status`, so this feature does not need a
database migration or a separate admin-account table.

## Roles and statuses

| UI label | API/DB value | Access |
| --- | --- | --- |
| Customer | `user` | Own shopping, wallet, session, order, and profile data |
| Operator | `operator` | Read-only operational APIs |
| Admin | `admin` | Administration APIs and all staff reads |

Account status can be `active`, `inactive`, or `blocked`. Only active accounts
can authenticate. Existing access requests also load the current database
record, so blocking or deactivating an account takes effect immediately.

## Admin API

All routes require an authenticated active admin.

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/admin/users` | List, search, filter, and paginate accounts |
| `POST` | `/api/v1/admin/users` | Create a customer, operator, or admin |
| `GET` | `/api/v1/admin/users/{user_id}` | Read one managed account |
| `PATCH` | `/api/v1/admin/users/{user_id}` | Update identity, role, status, or password |

The list endpoint supports `search`, `role`, `status`, `offset`, and `limit`.
Search matches full name, email, and phone number.

Accounts are not hard-deleted because users are referenced by sessions, orders,
wallets, QR tokens, and audit records. Admins use `inactive` or `blocked` instead.
An admin cannot remove their own admin role or deactivate/block their own
account. This prevents accidental lockout.

Role, status, and password changes revoke active refresh tokens. Passwords are
accepted only during create/reset, hashed by the backend, and never returned by
the API.

## Flutter admin flow

Open **Admin Dashboard → Users**. The screen supports:

- search by name, email, or phone;
- role and status filters;
- customer/operator/admin account creation;
- profile, role, and status editing;
- optional password reset;
- quick activate, inactive, and block actions.

The current admin can edit their own name, email, phone, and password. Their
role and active status controls are locked in the UI and validated again by the
backend.
