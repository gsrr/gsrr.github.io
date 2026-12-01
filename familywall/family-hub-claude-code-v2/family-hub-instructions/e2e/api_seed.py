"""Seed NON-PRODUCTION data for the external API test environment (run inside the backend container).

Creates (idempotently) three users in one family plus an unrelated family:
  alice_api  admin + banker            bob_api   member + depositor of one account
  carol_api  member without account    eve_api   another family (isolation checks)
Prints `KEY=VALUE` lines with the ids. Password of all users: api-test-password-1
Uses the normal service layer, so the data is exactly what the website would create.
"""

from sqlalchemy import select

from app.core.db import get_sessionmaker
from app.models import Bank, BankAccount, Family, FamilyMember, User
from app.schemas.bank import AccountCreate, BankCreate
from app.services import auth as auth_svc
from app.services import bank as bank_svc
from app.services import family as family_svc

PASSWORD = "api-test-password-1"

with get_sessionmaker()() as db, db.begin():
    def user(name: str, display: str) -> User:
        u = db.scalar(select(User).where(User.username == name))
        return u or auth_svc.register(db, name, PASSWORD, display)

    def family_of(owner: User, name: str) -> Family:
        f = db.scalar(select(Family).join(FamilyMember, FamilyMember.family_id == Family.id)
                      .where(Family.name == name, FamilyMember.user_id == owner.id))
        if f is None:
            f = db.get(Family, family_svc.create_family(db, owner, name)["id"])
        return f

    def member(f: Family, u: User) -> None:
        if not family_svc.get_membership(db, f.id, u.id):
            db.add(FamilyMember(family_id=f.id, user_id=u.id, role="member"))
            db.flush()

    def bank_account(f: Family, banker: User, owner: User) -> BankAccount:
        if db.scalar(select(Bank).where(Bank.family_id == f.id)) is None:
            bank_svc.create_bank(db, f.id, banker, BankCreate(confirm=True))
        bank = db.scalar(select(Bank).where(Bank.family_id == f.id))
        acc = db.scalar(select(BankAccount).where(BankAccount.bank_id == bank.id, BankAccount.owner_id == owner.id))
        if acc is None:
            acc = db.get(BankAccount, bank_svc.create_account(db, f.id, banker, AccountCreate(owner_id=owner.id))["id"])
        return acc

    alice, bob, carol, eve = (user("alice_api", "Alice"), user("bob_api", "Bob"),
                              user("carol_api", "Carol"), user("eve_api", "Eve"))
    fam = family_of(alice, "API 測試家")
    member(fam, bob)
    member(fam, carol)
    acc = bank_account(fam, alice, bob)
    other = family_of(eve, "另一個家")
    eacc = bank_account(other, eve, eve)
    print(f"FAMILY_ID={fam.id}")
    print(f"ALICE_ID={alice.id}")
    print(f"BOB_ID={bob.id}")
    print(f"CAROL_ID={carol.id}")
    print(f"BOB_ACCOUNT_ID={acc.id}")
    print(f"EVE_ID={eve.id}")
    print(f"EVE_FAMILY_ID={other.id}")
    print(f"EVE_ACCOUNT_ID={eacc.id}")
