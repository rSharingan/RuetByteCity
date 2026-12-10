# Official keyword coverage

Source [Night Watch Rule Language §§1.4–1.7 and 2](../Night_Watch_Rule_Language.pdf). Unknown keywords resolve to missing and may be omitted from response facts. The test suite exercises each expanded historical keyword at its specified cutoff or corresponding latest-event condition.

## Event fields

Read the exact value at the current event path. Absent and null values are missing. These fields are never echoed in response facts.

| Keyword | Type and meaning |
| --- | --- |
| `event.type` | enum: official event type |
| `event.amount` | integer: whole Taka on money events |
| `event.account_id` | string: customer's bank account on money events |
| `event.customer.id` | string: customer identifier |
| `event.customer.segment` | enum: STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY, GENERAL |
| `event.customer.age_band` | enum: 18-25, 26-35, 36-45, 46-59, 60+ |
| `event.customer.account_age_days` | integer: days since the account was opened |
| `event.customer.last_active_days` | integer: days since the last activity before tonight |
| `event.customer.avg_monthly_out` | integer: average monthly outgoing Taka |
| `event.customer.home_geo` | string: customer's usual city or district |
| `event.geo` | string: event city or district on TRANSFER, MFS_CASHOUT, LOGIN |
| `event.device_id` | string: device on TRANSFER, LOGIN, PASSWORD_RESET |
| `event.rail` | enum: NPSB, BEFTN, RTGS, INTERNAL on TRANSFER |
| `event.memo` | nullable string: customer's exact memo on TRANSFER or MFS_CASHOUT |
| `event.counterparty.account_id` | string: TRANSFER payee account |
| `event.counterparty.bank` | string: TRANSFER payee bank |
| `event.counterparty.name` | string: TRANSFER payee name |
| `event.counterparty.first_seen` | nullable date string: date customer first paid the TRANSFER payee |
| `event.agent_id` | string: MFS cash-out agent |
| `event.card_id` | string: card on CARD_TXN |
| `event.merchant.id` | string: merchant identifier on CARD_TXN |
| `event.merchant.category` | string: merchant category on CARD_TXN |
| `event.merchant.country` | string: merchant country on CARD_TXN |
| `event.entry_mode` | enum: ONLINE or POS on CARD_TXN |
| `event.biller_category` | string: type of bill on BILL_PAY |
| `event.source` | string: salary payer on SALARY_CREDIT |
| `event.source_country` | string: origin country on REMITTANCE_IN |
| `event.success` | boolean: whether LOGIN succeeded |
| `event.old_device_id` | string: device before DEVICE_CHANGE |
| `event.new_device_id` | string: device after DEVICE_CHANGE |
| `event.method` | string: method of PASSWORD_RESET |
| `event.beneficiary.account_id` | string: payee account on BENEFICIARY_ADD |
| `event.beneficiary.bank` | string: saved payee's bank on BENEFICIARY_ADD |
| `event.beneficiary.name` | string: saved payee's name on BENEFICIARY_ADD |
| `event.ref_seq` | integer: referenced sequence on ANALYST_VERDICT |
| `event.verdict` | enum: FRAUD or LEGIT on ANALYST_VERDICT |

## Built-in facts

| Keyword | Type and scope |
| --- | --- |
| `account.balance` | Integer or missing. pre-event available balance (whole Taka, money-out only). |
| `txn.hour` | Integer or missing. Dhaka clock hour 0�23 (money-out only). |
| `txn.geo_is_home` | Boolean or missing. event geo equals customer home geo (money-out with geo only). |
| `txn.amount_pct_of_monthly_avg` | Integer or missing. amount times 100 divided by max(1, average monthly outgoing), rounded down (money-out only). |
| `counterparty.is_new` | Boolean or missing. transfer payee the customer has never paid before (first_seen is null). |
| `counterparty.first_seen_days` | Integer or missing. Dhaka calendar days since this payee was first paid (transfer only). |
| `counterparty.confirmed_fraud` | Boolean or missing. analysts confirmed the transfer payee as fraudulent earlier in this night. |
| `counterparty.mins_since_beneficiary_add` | Integer or missing. whole minutes since latest earlier beneficiary addition for this customer and payee (transfer only). |

## Historical features

The current event must carry the matching key. Time windows include both endpoints. Eligible prior events include declined and held events. A missing current key yields null for every aggregate. When a key is present, empty count/sum/distinct gives zero. Empty max/last/since gives null. Latest-value and elapsed-time queries use the last eligible sequence.

| Keyword | Prior event types | Current/previous matching key | Window | Aggregate and selection | Include current |
| --- | --- | --- | --- | --- | --- |
| `f.agents_90m` | MFS_CASHOUT | `account_id` | 90 min | distinct of `agent_id` | Yes |
| `f.bills_20m` | BILL_PAY | `account_id` | 20 min | count | No |
| `f.card_30m` | CARD_TXN | `card_id` | 30 min | count | No |
| `f.card_cnt_5m` | CARD_TXN | `card_id` | 5 min | count | No |
| `f.card_count_10m` | CARD_TXN | `card_id` | 10 min | count | No |
| `f.card_max_120m` | CARD_TXN | `card_id` | 120 min | max of `amount` | Yes |
| `f.card_max_30m` | CARD_TXN | `card_id` | 30 min | max of `amount` | No |
| `f.card_txn_15m` | CARD_TXN | `card_id` | 15 min | count | No |
| `f.cash_count_60m` | MFS_CASHOUT | `customer.id` | 60 min | count | No |
| `f.cash_max_45m` | MFS_CASHOUT | `account_id` | 45 min | max of `amount` | No |
| `f.cashouts_10m` | MFS_CASHOUT | `account_id` | 10 min | count | No |
| `f.cp_senders_30m` | TRANSFER | `counterparty.account_id` | 30 min | distinct of `account_id` | Yes |
| `f.cust_amt_60m` | TRANSFER, LOGIN | `customer.id` | 60 min | sum of `amount` | No |
| `f.dev_big_60m` | TRANSFER, MFS_CASHOUT | `device_id` | 60 min | count where `amount` gte 10000 | No |
| `f.dev_fail_30m` | LOGIN | `device_id` | 30 min | count where `success` eq false | No |
| `f.dev_people_60m` | LOGIN, TRANSFER | `device_id` | 60 min | distinct of `customer.id` | No |
| `f.devices_60m` | LOGIN | `customer.id` | 60 min | distinct of `device_id` | No |
| `f.failed_25m` | LOGIN | `customer.id` | 25 min | count where `success` eq false | No |
| `f.last_memo` | TRANSFER | `account_id` | All earlier events | last of `memo` | No |
| `f.last_out_memo` | TRANSFER, MFS_CASHOUT | `account_id` | All earlier events | last of `memo` | No |
| `f.last_reset_method` | PASSWORD_RESET | `customer.id` | All earlier events | last of `method` | No |
| `f.mins_since_device_change` | DEVICE_CHANGE | `customer.id` | All earlier events | since | No |
| `f.mins_since_fail` | LOGIN | `customer.id` | All earlier events | since where `success` eq false | No |
| `f.mins_since_login` | LOGIN | `customer.id` | All earlier events | since where `success` eq true | No |
| `f.mins_since_out` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | All earlier events | since | No |
| `f.mins_since_reset` | PASSWORD_RESET | `customer.id` | All earlier events | since | No |
| `f.mins_since_sim_swap` | SIM_SWAP | `customer.id` | All earlier events | since | No |
| `f.new_device` | DEVICE_CHANGE | `customer.id` | All earlier events | last of `new_device_id` | No |
| `f.out_cnt_60m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 60 min | count | No |
| `f.out_new_sum_90m` | TRANSFER | `account_id` | 90 min | sum of `amount` where `counterparty.first_seen` eq none | No |
| `f.out_sum_30m_inc` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 30 min | sum of `amount` | Yes |
| `f.payers_60m` | TRANSFER | `counterparty.account_id` | 60 min | distinct of `account_id` | No |
| `f.senders_15m` | TRANSFER | `counterparty.account_id` | 15 min | distinct of `account_id` | Yes |
| `f.senders_to_cp_60m` | TRANSFER | `counterparty.account_id` | 60 min | distinct of `account_id` | Yes |
| `f.small_card_10m` | CARD_TXN | `card_id` | 10 min | count where `amount` lte 100 | No |
| `f.tr_max_60m` | TRANSFER | `account_id` | 60 min | max of `amount` | No |
| `f.failed_logins_20m` | LOGIN | `customer.id` | 20 min | count where `success` eq false | No |
| `f.failed_logins_30m` | LOGIN | `customer.id` | 30 min | count where `success` eq false | No |
| `f.failed_logins_45m` | LOGIN | `customer.id` | 45 min | count where `success` eq false | No |
| `f.failed_logins_60m` | LOGIN | `customer.id` | 60 min | count where `success` eq false | No |
| `f.out_count_10m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 10 min | count | No |
| `f.out_count_15m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 15 min | count | No |
| `f.out_count_20m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 20 min | count | No |
| `f.out_count_25m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 25 min | count | No |
| `f.out_count_30m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 30 min | count | No |
| `f.out_sum_15m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 15 min | sum of `amount` | No |
| `f.out_sum_30m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 30 min | sum of `amount` | No |
| `f.out_sum_60m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 60 min | sum of `amount` | No |
| `f.out_sum_90m` | TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY | `account_id` | 90 min | sum of `amount` | No |

Coverage: 36 event-field keywords, 8 built-in facts and 49 historical feature keywords after expanding official window families.
