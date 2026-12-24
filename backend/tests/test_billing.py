"""Worked examples of SRS 10.12 and the due-date rules. No database."""
from datetime import date
from decimal import Decimal as D

from app.services.billing import Line, bills, build_lines, due_date, overlapping, periods, yearly


def run(lines, start, anchor="CALENDAR", method="ACTUAL_DAYS", due=5, **kw):
    return bills(lines, agreement_start=start, anchor=anchor, method=method, due_days=[(start, due)], **kw)


def rent(amount, start, end=None, frequency="MONTHLY", **kw):
    return Line("u1", "RENT", D(amount), frequency, start, end, **kw)


def test_first_month_proration_e1_e2_e3_e4():
    assert run([rent("600", date(2027, 6, 11))], date(2027, 6, 11))[0].total == D("400.00")
    assert run([rent("750", date(2027, 7, 17))], date(2027, 7, 17))[0].total == D("362.90")
    assert run([rent("580", date(2028, 2, 15))], date(2028, 2, 15))[0].total == D("300.00")
    assert run([rent("750", date(2027, 7, 17))], date(2027, 7, 17), method="DAYS_30")[0].total == D("375.00")


def test_move_out_proration_e5():
    b = run([rent("600", date(2027, 5, 1), date(2027, 6, 10))], date(2027, 5, 1))
    assert [x.total for x in b] == [D("600.00"), D("200.00")]


def test_mid_month_escalation_e6():
    lines = build_lines({"charges": [{"unit_id": "u1", "charge_code": "RENT", "amount": "1000", "frequency": "MONTHLY", "start": "2027-03-01", "end": None}],
                         "escalations": [{"charge_code": "RENT", "unit_id": None, "effective_from": "2028-03-16", "method": "PERCENT", "value": "5"}]})
    march = run(lines, date(2027, 3, 1), from_date=date(2028, 3, 1))[0]
    assert [i.amount for i in march.items] == [D("483.87"), D("541.94")] and march.total == D("1025.81")
    # a 30-day basis never bills more or less than 30 days for a full month
    assert sum(i.days for i in march.items) == 31
    thirty = run(lines, date(2027, 3, 1), method="DAYS_30", from_date=date(2028, 3, 1))[0]
    assert [i.amount for i in thirty.items] == [D("500.00"), D("525.00")]


def test_escalation_on_the_first_of_january():  # AT-PRC-01
    lines = build_lines({"charges": [{"unit_id": "u1", "charge_code": "RENT", "amount": "1000", "frequency": "MONTHLY", "start": "2027-01-01", "end": None}],
                         "escalations": [{"unit_id": "u1", "effective_from": "2028-01-01", "method": "PERCENT", "value": "5"}]})
    january = run(lines, date(2027, 1, 1), from_date=date(2028, 1, 1))[0]
    assert january.total == D("1050.00") and january.items[0].line.description == "Escalation 2028"


def test_daily_weekly_and_annual_e7_e8():
    assert run([rent("35", date(2027, 5, 3), date(2027, 5, 5), "DAILY")], date(2027, 5, 3), "ANNIVERSARY")[0].total == D("105.00")
    assert run([rent("210", date(2027, 5, 3), date(2027, 5, 12), "WEEKLY")], date(2027, 5, 3), "ANNIVERSARY")[0].total == D("300.00")  # 10 days
    assert run([rent("12000", date(2028, 1, 1), date(2028, 2, 29), "ANNUAL")], date(2028, 1, 1))[0].total == D("1967.21")


def test_due_day_31_and_anniversary_month_ends_e9():  # AT-PRC-02, TC-BILL-003
    assert due_date(date(2027, 4, 1), date(2027, 4, 1), 31) == date(2027, 4, 30)
    assert due_date(date(2028, 2, 1), date(2028, 2, 1), 31) == date(2028, 2, 29)
    gen = periods("MONTHLY", "ANNIVERSARY", date(2028, 1, 31), date(2028, 1, 31))
    starts = [next(gen)[0] for _ in range(4)]
    assert starts == [date(2028, 1, 31), date(2028, 2, 29), date(2028, 3, 31), date(2028, 4, 30)]
    b = run([rent("500", date(2028, 1, 31))], date(2028, 1, 31), "ANNIVERSARY", due=31)
    assert [x.due_date for x in b[1:5]] == [date(2028, 2, 29), date(2028, 3, 31), date(2028, 4, 30), date(2028, 5, 31)]
    assert {x.total for x in b} == {D("500.00")}


def test_quarterly_and_first_due_date():
    b = run([rent("3000", date(2027, 2, 1))], date(2027, 2, 1), due=5) and run([rent("3000", date(2027, 2, 1), frequency="QUARTERLY")], date(2027, 2, 1), due=5)
    assert (b[0].period_start, b[0].period_end, b[0].total) == (date(2027, 2, 1), date(2027, 3, 31), D("1966.67"))  # 59 of 90 days
    assert b[0].due_date == date(2027, 2, 1)  # never before the charge begins
    assert (b[1].total, b[1].due_date) == (D("3000.00"), date(2027, 4, 5))


def test_custom_periods():  # AT-PRC-101
    b = run([rent("3600", date(2027, 1, 1), date(2028, 6, 30), "MONTHS_6")], date(2027, 1, 1))
    assert [(x.period_start, x.total) for x in b] == [(date(2027, 1, 1), D("3600.00")), (date(2027, 7, 1), D("3600.00")), (date(2028, 1, 1), D("3600.00"))]
    b = run([rent("3500", date(2027, 11, 15), frequency="MONTHS_7")], date(2027, 11, 15), "ANNIVERSARY")
    assert (b[0].period_end, b[1].period_start, b[1].total) == (date(2028, 6, 14), date(2028, 6, 15), D("3500.00"))
    assert yearly(D("4200"), "MONTHS_7") == yearly(D("600"), "MONTHLY")


def test_promotion_and_rent_free_lines():
    lines = build_lines({"charges": [{"unit_id": "u1", "charge_code": "RENT", "amount": "1000", "frequency": "MONTHLY", "start": "2027-01-01", "end": "2027-12-31"}],
                         "rent_free": [{"start": "2027-01-01", "end": "2027-01-31"}], "promotions": [{"start": "2027-02-01", "end": "2027-03-31", "method": "PERCENT", "value": "10"}]})
    assert [(x.kind, x.amount) for x in lines] == [("RENT_FREE", D("0")), ("PROMOTION", D("900.00")), ("BASE", D("1000"))]
    assert [x.total for x in run(lines, date(2027, 1, 1))[:4]] == [D("0.00"), D("900.00"), D("900.00"), D("1000.00")]
    assert not overlapping(lines) and overlapping([*lines, rent("1", date(2027, 5, 1), date(2027, 5, 2))])


def test_only_twelve_periods_and_riel_without_decimals():
    assert len(run([rent("600", date(2027, 1, 1))], date(2027, 1, 1))) == 12
    assert run([rent("1000000", date(2027, 7, 17))], date(2027, 7, 17), minor_units=0)[0].total == D("483871")
