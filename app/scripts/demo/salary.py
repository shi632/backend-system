"""Seed the Salary DB: one encrypted salary record per employee (USD)."""

import datetime as dt

from app.models import model as D

from ._common import make, nid, sal


def seed_salary(name_to_empid):
    print("Salary DB: one encrypted salary (+allowances/deductions) per employee ...")
    from app.utils.encryption import get_encryption_service

    svc = get_encryption_service()
    admin = name_to_empid["Admin User"][0]
    count = 0
    for i, (name, (eid, role)) in enumerate(name_to_empid.items()):
        dek = svc.generate_dek()
        wrapped = svc.wrap_dek(dek)

        def enc(v):
            return svc.encrypt_field(str(v), dek)

        # Realistic US monthly compensation: $6,500 base + $400 per seniority step.
        base = 6500 + i * 400                 # base salary
        bonus = round(base * 0.10, 2)         # performance bonus
        health = 350.0                        # health insurance subsidy (employer cost)
        match_401k = round(base * 0.04, 2)    # 401(k) employer match
        gross = round(base + bonus, 2)

        # Employee deductions (taken from gross)
        fed_tax = round(gross * 0.18, 2)      # Federal income tax
        state_tax = round(gross * 0.05, 2)    # State tax
        ss = round(gross * 0.062, 2)          # Social Security (6.2%)
        medicare = round(gross * 0.0145, 2)   # Medicare (1.45%)
        contrib_401k = round(base * 0.05, 2)  # Employee 401(k) contribution

        emp_ded = round(fed_tax + state_tax + ss + medicare + contrib_401k, 2)
        er_ded = round(ss + medicare + health + match_401k, 2)  # Employer-side
        take_home = round(gross - emp_ded, 2)
        ctc_monthly = round(gross + er_ded, 2)
        ctc_annual = round(ctc_monthly * 12, 2)

        sid = nid()
        make(sal, D.EmployeeSalary, id=sid, employee_id=eid,
             effective_from=dt.date(2026, 1, 1), currency="USD",
             gross_salary_enc=enc(gross), employer_deductions_total_enc=enc(er_ded),
             employee_deductions_total_enc=enc(emp_ded), take_home_enc=enc(take_home),
             ctc_monthly_enc=enc(ctc_monthly), ctc_annual_enc=enc(ctc_annual),
             kek_key_id=svc.get_kek_key_id(), dek_wrapped=wrapped,
             created_by=admin, updated_by=admin)
        sal.flush()
        for comp, amt in [("Base Salary", base),
                          ("Performance Bonus", bonus),
                          ("Health Insurance Subsidy", health),
                          ("401(k) Employer Match", match_401k)]:
            make(sal, D.SalaryAllowance, id=nid(), salary_id=sid, component_type=comp,
                 component_name_enc=enc(comp), amount_enc=enc(amt))
        for cat, comp, amt in [("Statutory", "Federal Income Tax", fed_tax),
                               ("Statutory", "State Income Tax", state_tax),
                               ("Statutory", "Social Security", ss),
                               ("Statutory", "Medicare", medicare),
                               ("Voluntary", "401(k) Contribution", contrib_401k)]:
            make(sal, D.SalaryDeduction, id=nid(), salary_id=sid,
                 deduction_category=cat, component_type=comp,
                 component_name_enc=enc(comp), amount_enc=enc(amt))
        count += 1
    sal.commit()
    print(f"  salaries={count} (each with 4 allowances + 5 deductions, USD, encrypted)")
