from datetime import date

from sqlmodel import Session, SQLModel, select

from .db import engine
from .models import Benefit, Category, CategoryBenefit, EligibilityRule


def init_db() -> None:
    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        if session.exec(select(Category)).first() is not None:
            return  # демо-данные уже есть

        categories = {
            "Пенсионеры": "Граждане пенсионного возраста",
            "Многодетные семьи": "Семьи с тремя и более детьми",
            "Студенты": "Студенты очной формы обучения",
            "Ветераны труда": "Граждане со званием «Ветеран труда»",
        }
        cats = {}
        for name, description in categories.items():
            cats[name] = Category(name=name, description=description)
            session.add(cats[name])

        benefits = {
            "transport": Benefit(name="Бесплатный проезд в городском транспорте", type="transport"),
            "discount": Benefit(name="Скидка на коммунальные услуги", type="discount"),
            "payment": Benefit(name="Ежемесячная денежная выплата", type="payment"),
        }
        for benefit in benefits.values():
            session.add(benefit)
        session.flush()

        start = date(2026, 1, 1)
        links = [
            ("Пенсионеры", "transport"), ("Пенсионеры", "discount"),
            ("Многодетные семьи", "discount"), ("Многодетные семьи", "payment"),
            ("Студенты", "transport"),
            ("Ветераны труда", "transport"), ("Ветераны труда", "payment"),
        ]
        for cat_name, ben_key in links:
            session.add(CategoryBenefit(category_id=cats[cat_name].id, benefit_id=benefits[ben_key].id,
                                        valid_from=start))

        rules = [
            ("Пенсионеры", "pension_certificate", 60, None, "Пенсионное удостоверение, возраст от 60 лет"),
            ("Многодетные семьи", "large_family_certificate", None, None, "Удостоверение многодетной семьи"),
            ("Студенты", "student_card", 14, 35, "Студенческий билет, возраст от 14 до 35 лет"),
            ("Ветераны труда", "veteran_certificate", 50, None, "Удостоверение ветерана труда"),
        ]
        for cat_name, doc, min_age, max_age, description in rules:
            session.add(EligibilityRule(category_id=cats[cat_name].id, required_doc_type=doc,
                                        min_age=min_age, max_age=max_age, description=description))
        session.commit()
