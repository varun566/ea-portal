# Data model

```mermaid
erDiagram
    USER ||--o{ APPLICATION : "student"
    USER |o--o{ APPLICATION : "advisor"
    PROGRAM ||--o{ APPLICATION : has
    APPLICATION ||--o{ QUESTIONNAIRE_RESPONSE : has
    QUESTIONNAIRE ||--o{ QUESTIONNAIRE_RESPONSE : "exact version answered"
    APPLICATION ||--o{ INSURANCE_CERTIFICATE : "latest counts"
    APPLICATION ||--o{ RISK_FLAG : has
    APPLICATION ||--o{ LEDGER_ENTRY : has
    USER ||--o{ LEDGER_ENTRY : "created by"
    USER |o--o{ INSURANCE_CERTIFICATE : "verified by"
    USER |o--o{ AUDIT_LOG : "actor, blank for nightly job"

    PROGRAM {
        string code UK
        string program_type
        date start_date
        date end_date
        int fee_cents
        bool active
    }
    QUESTIONNAIRE {
        string name "unique with version"
        int version
        json schema "never changes once saved"
        bool required
        bool active "one active version per name"
        json program_types
    }
    APPLICATION {
        string status
        datetime submitted_at "student and program are unique together"
    }
    QUESTIONNAIRE_RESPONSE {
        json answers
        datetime submitted_at
    }
    INSURANCE_CERTIFICATE {
        string policy_number
        date coverage_start
        date coverage_end
        file file "PDF, up to 5 MB"
        datetime uploaded_at
        datetime verified_at
    }
    RISK_FLAG {
        string kind "one open flag per kind"
        datetime first_detected
        datetime last_detected
        datetime last_reminded
        datetime resolved_at
    }
    LEDGER_ENTRY {
        string kind
        int amount_cents "always positive"
        string memo
        datetime created_at
    }
    AUDIT_LOG {
        string action
        string object_type
        int object_id
        json before
        json after
    }
```

Roles are Django groups: Student, Advisor, EA Admin, Risk Officer.

## Ledger sign convention

A balance is what the student owes, in integer cents:

```
balance = FEE + REFUND + ADJUSTMENT_UP - DEPOSIT - SCHOLARSHIP - ADJUSTMENT_DOWN
```

Amounts are always positive; the kind decides the direction. A negative balance is a credit owed to the
student. A refund pays that credit out, so it moves the balance **up**, toward zero:

| Entry | Amount | Balance after |
|---|---|---|
| FEE | 1,000.00 | 1,000.00 |
| DEPOSIT | 1,300.00 | -300.00 (credit) |
| REFUND | 300.00 | 0.00 |

Rows cannot be updated or deleted. Django raises `AppendOnlyError`, and a Postgres trigger
(`0003_ledger_append_only`) blocks any other client. Mistakes are fixed with an adjustment.
