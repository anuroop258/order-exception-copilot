CREATE TABLE IF NOT EXISTS exception_cases (
    case_id uuid PRIMARY KEY,
    report jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS review_decisions (
    case_id uuid PRIMARY KEY REFERENCES exception_cases(case_id),
    approved boolean NOT NULL,
    reviewer text NOT NULL CHECK (length(reviewer)>0),
    reason text NOT NULL CHECK (length(reason)>0),
    decided_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (case_id, approved)
);
CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_id uuid PRIMARY KEY,
    case_id uuid UNIQUE NOT NULL,
    approved boolean NOT NULL DEFAULT true CHECK (approved IS TRUE),
    draft jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (case_id, approved) REFERENCES review_decisions(case_id, approved)
);
