# Byte & Brew - Smart Restaurant POS & Kitchen Management System

## Project Overview

Byte & Brew is a modern web-based Restaurant Point-of-Sale (POS) and
Kitchen Management System designed to digitize cafe operations.

The platform connects the complete restaurant workflow:

**Admin → Employee → Kitchen → Customer → Reports**

It manages products, tables, orders, payments, kitchen workflow, and
business analytics in one centralized system.

------------------------------------------------------------------------

## Problem Statement

Restaurants commonly face:

-   Manual order handling
-   Delays between cashier and kitchen
-   Billing management issues
-   Difficulty tracking tables
-   Lack of real-time business insights

Byte & Brew provides a complete digital solution to automate restaurant
operations.

------------------------------------------------------------------------

# Features

## Admin Management

Admin can manage:

-   Products
-   Categories
-   Employees
-   Floor and Tables
-   Payment Methods
-   Coupons and Promotions
-   Reports

## POS Terminal

Employees can:

-   Select tables
-   Create orders
-   Search products
-   Manage cart
-   Apply discounts
-   Send orders to kitchen
-   Process payments
-   Generate receipts

## Kitchen Display System

Kitchen receives orders instantly.

Workflow:

To Cook → Preparing → Completed

Features:

-   Live order tickets
-   Status tracking
-   Item completion tracking

## Payment System

Supported:

-   Cash
-   Card / Digital Payment
-   UPI QR

Includes receipt generation and customer email receipts.

## Analytics Dashboard

Provides:

-   Total Orders
-   Revenue
-   Average Order Value
-   Sales Trends
-   Top Products
-   Category Performance

------------------------------------------------------------------------

# Application Workflow

Admin Setup ↓ Employee Login ↓ Select Table ↓ Create Order ↓ Send To
Kitchen ↓ Food Preparation ↓ Payment ↓ Receipt ↓ Reports

------------------------------------------------------------------------

# Local Setup

## Requirements

PostgreSQL and Redis must be running. Redis backs the Channels layer
used by the Kitchen Display System.

## Backend

```bash
cd backend
python -m venv venv
./venv/bin/pip install -r requirements.txt

cp .env.example .env       # then edit it
```

Configuration is read from `backend/.env` — nothing sensitive is
committed. At minimum set `DJANGO_SECRET_KEY` and the `POSTGRES_*`
values. Generate a key with:

```bash
./venv/bin/python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"
```

`DJANGO_DEBUG=False` (the default) requires `DJANGO_SECRET_KEY` and
`DJANGO_ALLOWED_HOSTS` to be set; the server refuses to start without
them rather than falling back to an insecure default.

Then apply migrations and create the first admin:

```bash
./venv/bin/python manage.py migrate
./venv/bin/python manage.py createsuperuser
```

Run it with Daphne so websockets work (`runserver` serves HTTP only):

```bash
./venv/bin/daphne -b 0.0.0.0 -p 8000 config.asgi:application
```

## Frontend

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

`VITE_API_BASE_URL` must point at the backend; the websocket URL is
derived from it.

## Tests

The suite runs on in-memory sqlite, so neither Postgres nor Redis is
needed:

```bash
cd backend
./venv/bin/python manage.py test --settings=config.settings_test
```

------------------------------------------------------------------------

# Roles and Permissions

Authorisation is driven by `User.role`, not Django's `is_staff` flag.

| Area | admin | cashier | kitchen |
| --- | --- | --- | --- |
| Menu (products, categories) | read/write | read | read |
| Coupons and promotions | read/write | read | read |
| Floors and tables | read/write | read, seat/clear | read |
| Customers | read/write | read/write | no access |
| Orders | full | create/edit | no access |
| Order deletion | yes | no | no |
| Payments | read/write | read/write | no access |
| Kitchen display | read/write | read | read/write |
| Inventory, reservations, reports | full | no access | no access |
| Employee accounts | full | no access | no access |

Websocket streams are authenticated with the same access token and
gated by role: `ws/kds/` (kitchen, admin, cashier), `ws/cashier/`
(cashier, admin) and `ws/admin-alerts/` (admin only).

------------------------------------------------------------------------

# Technology Stack

## Frontend

-   React JS
-   Vite

## Backend

-   Django

## Database

-   PostgreSQL

------------------------------------------------------------------------

# System Architecture

React + Vite Frontend

↓

Django Backend (REST APIs)

↓

PostgreSQL Database

↓

Kitchen Display System

------------------------------------------------------------------------

# Database Entities

-   Users
-   Employees
-   Products
-   Categories
-   Customers
-   Orders
-   Order Items
-   Payments
-   Tables
-   Promotions

------------------------------------------------------------------------

# User Roles

## Admin

Manages the complete system.

## Employee

Handles customer orders and payments.

## Kitchen Staff

Manages food preparation stages.

------------------------------------------------------------------------

# Team Members

## Manish Suthar

Diploma in Computer Engineering\
Parul University

## Smit Parekh

Diploma in Computer Engineering\
Parul University

## Devraj Gharia

Diploma in Computer Engineering\
Parul University

------------------------------------------------------------------------

# Future Enhancements

-   AI sales prediction
-   Online ordering
-   Inventory management
-   Mobile application
-   Smart recommendations

------------------------------------------------------------------------

# Conclusion

Byte & Brew creates a smart restaurant ecosystem by connecting order
management, kitchen operations, payments, and analytics into a single
digital platform.
