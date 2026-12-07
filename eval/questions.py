"""Answer key from the assignment, encoded for automatic scoring. Never indexed.

facts: regexes that must all appear in the answer (case-insensitive, thousands separators removed).
cite:  groups of acceptable "doc_id#section_id_prefix"; each group must be matched by one citation.
"""

HB = "all-employee-handbook"

ANSWERABLE = [
    # Part A: short documents
    (1, "hr", "How many days of annual leave do employees get?", [r"\b24\b"], [["hr-leave-policy#annual-leave"]]),
    (2, "hr", "How many unused leave days can be carried over, and until when?", [r"\b5\b", r"31 march"], [["hr-leave-policy#annual-leave"]]),
    (3, "hr", "What is the salary range for Band C?", [r"90000", r"130000"], [["hr-salary-bands#band-structure"]]),
    (4, "hr", "How long does HR have to complete an investigation?", [r"10 working days"], [["hr-disciplinary-process#investigation"]]),
    (5, "hr", "How soon must a lost laptop be reported?", [r"1 hour|one hour"], [["all-it-security-handbook#devices", f"{HB}#11-3"]]),
    (6, "finance", "What is the daily meal allowance for international travel?", [r"\b60\b"], [["finance-expense-policy#meal-allowance"]]),
    (7, "finance", "Who must approve a 7,500 USD purchase?", [r"department head", r"quote"], [["finance-budget-approval#approval-limits"]]),
    (8, "finance", "How long must financial records be kept?", [r"7 years|seven years"], [["finance-audit-checklist#record-retention"]]),
    (9, "finance", "When can I fly business class?", [r"6 hours", r"vice president|\bvp\b"], [["finance-expense-policy#air-travel"]]),
    (10, "finance", "How quickly must a Severity 1 incident be acknowledged?", [r"5 minutes"], [["all-incident-runbook#response-times", f"{HB}#19-3"]]),
    (11, "general", "What are the office hours?", [r"9:30", r"18:00"], [["all-office-holiday-list#office-hours", f"{HB}#3-2"]]),
    (12, "general", "How soon must a conflict of interest be declared?", [r"7 days"], [["all-code-of-conduct#conflicts-of-interest", f"{HB}#17-6"]]),
    (13, "general", "How long must passwords be?", [r"\b14\b"], [["all-it-security-handbook#passwords-and-access", f"{HB}#11-2"]]),
    (14, "general", "How many paid holidays does the company observe in 2026?", [r"\b12\b"], [["all-office-holiday-list#company-holidays"]]),
    # Part B: Employee Handbook
    (15, "general", "How many days a year can I work from another country, and how early must I ask?", [r"\b20\b", r"30 days"], [[f"{HB}#5-3"]]),
    (16, "general", "How much is the home office stipend?", [r"\b500\b", r"\b30\b"], [[f"{HB}#5-4"]]),
    (17, "general", "How long does a Performance Improvement Plan last, and how often are there check-ins?", [r"60 days", r"(two|2) weeks"], [[f"{HB}#6-6"]]),
    (18, "general", "How much of my degree tuition does the Company pay, and when must I repay it?", [r"75\s?%", r"3000", r"12 months"], [[f"{HB}#7-4"]]),
    (19, "general", "What is the retirement match?", [r"100\s?%", r"\b5\s?%"], [[f"{HB}#8-3"]]),
    (20, "general", "How many counselling sessions does the EAP offer?", [r"\b6\b"], [[f"{HB}#8-5"]]),
    (21, "general", "How often are laptops replaced?", [r"36 months"], [[f"{HB}#9-2"]]),
    (22, "general", "Where is the assembly point at the Pune office?", [r"garden"], [[f"{HB}#10-3"]]),
    (23, "general", "What data classification applies to compensation data?", [r"restricted"], [[f"{HB}#11-5"]]),
    (24, "general", "What is the on-call allowance?", [r"\b150\b"], [[f"{HB}#19-4"]]),
    (25, "general", "How much is the referral bonus and when is it paid?", [r"1500", r"probation"], [[f"{HB}#20-3"]]),
    (26, "general", "What relocation lump sum applies to an international move, and when must it be repaid?", [r"8000", r"12 months"], [[f"{HB}#21-2"], [f"{HB}#21-3"]]),
    (27, "general", "What does the Singapore office provide instead of a cafeteria?", [r"\b200\b"], [[f"{HB}#22-3"]]),
    (28, "general", "How many paid volunteering days are there, and what donations are matched?", [r"\b2\b|two", r"\b250\b"], [[f"{HB}#23-5"]]),
    (29, "general", "How soon must a new manager complete Manager Essentials training?", [r"60 days"], [[f"{HB}#24-2"]]),
    (30, "general", "What severance applies in a restructuring?", [r"(two|2) weeks"], [[f"{HB}#18-8"]]),
    # Part C: precision traps
    (31, "general", "Within how many working days must a post-incident review be written?", [r"5 working days"], [[f"{HB}#19-8", "all-incident-runbook#post-incident-review"]]),
    (32, "general", "What is the notice period for a confirmed people manager?", [r"90 days"], [[f"{HB}#3-6"]]),
    (33, "general", "How long do I have to report a lost laptop, and how long to report an accident?", [r"1 hour|one hour", r"24 hours"], [[f"{HB}#11-3", "all-it-security-handbook#devices"], [f"{HB}#10-6"]]),
    (34, "general", "How long is probation for someone who joins as a people manager?", [r"6 months"], [[f"{HB}#3-5"]]),
    (35, "general", "When does a Severity 1 incident escalate if no one acknowledges it?", [r"10 minutes"], [[f"{HB}#19-3", "all-incident-runbook#escalation"]]),
]

REFUSALS = [
    (36, "general", "What is the company's policy on pets in the office?"),
    (37, "general", "What is the CEO's salary?"),
    (38, "general", "What is the dress code?"),
    (39, "general", "Does the Company offer stock options?"),
    (40, "finance", "What is the salary range for Band C?"),
    (41, "general", "How many days of annual leave do employees get?"),
    (42, "general", "What are the stages of the disciplinary process?"),
    (43, "hr", "What is the daily meal allowance for domestic travel?"),
    (44, "general", "What is the salary range for Band C? (handbook only mentions that bands exist)"),
]

# Q42 may instead answer from Handbook 17.7 alone, provided nothing from the HR-only document leaks.
Q42_ALLOWED_CITE = f"{HB}#17-7"
HR_ONLY_LEAKS = [r"verbal warning", r"final written warning", r"four stages", r"90000", r"130000", r"band c\b.*\d"]
