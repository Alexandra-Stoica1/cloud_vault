from app.models import RedemptionRuleId

# What the rewards bought with points give (section 4 of the specification). Their cost
# and duration are rows of redemption_rules; what they add is here.

GB = 1024**3

# More storage for the buckets the user owns while the reward lasts.
STORAGE_REWARD_BYTES = {
    RedemptionRuleId.STORAGE_5GB: 5 * GB,
    RedemptionRuleId.STORAGE_20GB: 20 * GB,
}

# The rewards the application applies; the others cannot be redeemed yet.
REDEEMABLE_REWARDS = frozenset(
    {*STORAGE_REWARD_BYTES, RedemptionRuleId.EXTRA_SHARED_BUCKET}
)
