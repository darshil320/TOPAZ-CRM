"""Staff role groups — the one place each "who counts as …" decision lives (0052).

Pure constants, no I/O. Mirrors the SQL helpers of migration 0052 so the API (which
runs on the service-role connection, where RLS does not apply) and the database agree:

    OWNER_LEVEL ⇔ is_owner()       owner, super_admin
    VIEW_ALL    ⇔ can_view_all()   + admin: sees and edits everything, removes nothing
    DISPATCH    ⇔ is_dispatcher()  + front_desk: attaches walk-ins, quotes on behalf
"""

OWNER_LEVEL = frozenset({"owner", "super_admin"})
VIEW_ALL = OWNER_LEVEL | {"admin"}
DISPATCH = VIEW_ALL | {"front_desk"}

# May never remove anything — delete, deactivate, retire, cancel.
NO_REMOVAL = frozenset({"admin"})

# Who a walk-in can be assigned to, and who a quotation can be prepared for.
SELLING = frozenset({"salesperson"})

# Never see photos of a customer (their home, their site) — mirrors 0052's media_select.
CUSTOMER_MEDIA_HIDDEN = frozenset({"workshop_manager", "delivery", "front_desk"})

# Product catalog (0053). PRICE_VIEW ⇔ can_view_prices(): everyone who sells or bills.
# workshop_manager and delivery are left out on purpose — a vendor workshop's manager is
# an outside party, the same reason job cards carry no prices (0027).
PRICE_VIEW = VIEW_ALL | {"salesperson", "front_desk", "telecaller", "accounts"}
# STOCK_VIEW ⇔ can_view_stock(): every staff role — a driver needs to know a piece is
# in the Godown before driving there.
STOCK_VIEW = PRICE_VIEW | {"workshop_manager", "delivery"}
# Create/edit products, set stock, upload catalog photos, print QR stickers. The front
# desk runs the stock catalog day to day (0055). Deactivating one is a removal, so
# NO_REMOVAL still applies on top.
PRODUCT_MANAGE = VIEW_ALL | {"front_desk"}

# May read and answer ANY enquiry's WhatsApp thread (0061). An assignee or the person who
# captured the lead may too — see authz.assert_can_chat_with_lead.
LEAD_CHAT_ANY = DISPATCH | {"telecaller"}

# Preferred first when an alert has to fall back to "the owner": the business owner,
# then a super_admin when no owner account exists.
OWNER_FALLBACK_ORDER_SQL = (
    "role IN ('owner', 'super_admin') AND active = true"
    " ORDER BY (role = 'owner') DESC, created_at ASC"
)
