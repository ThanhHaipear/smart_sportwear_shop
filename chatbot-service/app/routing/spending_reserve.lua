-- All KEYS share one Redis Cluster hash tag. No external calls in this script.
-- control, wallet, reservation, request, principal-rate, all-guests-rate
local epoch, policy, owner = ARGV[1], ARGV[2], ARGV[3]
local amount, daily_cap, request_cap = tonumber(ARGV[4]), tonumber(ARGV[5]), tonumber(ARGV[6])
local principal_cap, guest_cap = tonumber(ARGV[7]), tonumber(ARGV[8])
local guest, request_ttl = ARGV[9] == '1', tonumber(ARGV[10])
if redis.call('HGET',KEYS[1],'enabled') ~= '1' or redis.call('HGET',KEYS[1],'policy') ~= policy
  or redis.call('HGET',KEYS[1],'epoch') ~= epoch or redis.call('HGET',KEYS[2],'epoch') ~= epoch then
  return {0,'policy_unavailable'}
end
if redis.call('HGET',KEYS[2],'halted') == '1' then return {0,'wallet_halted'} end
if redis.call('EXISTS',KEYS[3]) == 1 then return {0,'duplicate_reservation'} end
local previous = redis.call('HGET',KEYS[4],'owner')
if previous and previous ~= owner then return {0,'duplicate_request'} end
local charge = tonumber(redis.call('HGET',KEYS[4],'charge') or '0')
if charge + amount > request_cap then return {0,'request_budget_exhausted'} end
local now = tonumber(redis.call('TIME')[1])
local day, minute = math.floor(now/86400), math.floor(now/60)
local prefix = 'd:'..day..':'
local held = tonumber(redis.call('HGET',KEYS[2],prefix..'held') or '0')
local spent = tonumber(redis.call('HGET',KEYS[2],prefix..'spent') or '0')
if held + spent + amount > daily_cap then return {0,'daily_budget_exhausted'} end
local function rate(key)
  if tonumber(redis.call('HGET',key,'minute') or '-1') ~= minute then return 0 end
  return tonumber(redis.call('HGET',key,'count') or '0')
end
local principal_count, guest_count = rate(KEYS[5]), rate(KEYS[6])
if not previous and principal_count >= principal_cap then return {0,'principal_rate_limited'} end
if not previous and guest and guest_count >= guest_cap then return {0,'global_guest_rate_limited'} end
-- Validate before mutation; Lua atomic execution does not undo earlier writes on errors.
-- Leave an admission kill-switch set if any later command fails mid-script.
redis.call('HSET',KEYS[2],'halted',1)
redis.call('HINCRBY',KEYS[2],prefix..'held',amount)
redis.call('HINCRBY',KEYS[2],prefix..'pending',1)
redis.call('HSET',KEYS[3],'epoch',epoch,'owner',owner,'day',day,'amount',amount,
  'state','held','request',KEYS[4],'created',now,'policy',policy,
  'input_rate',ARGV[11],'output_rate',ARGV[12],'max_input',ARGV[13],'max_output',ARGV[14],'target',ARGV[15])
-- Unresolved reservations have no TTL and are never automatically released.
redis.call('HSET',KEYS[4],'owner',owner,'charge',charge+amount)
redis.call('EXPIRE',KEYS[4],request_ttl)
if not previous then
  redis.call('HSET',KEYS[5],'minute',minute,'count',principal_count+1)
  redis.call('EXPIRE',KEYS[5],120)
  if guest then
    redis.call('HSET',KEYS[6],'minute',minute,'count',guest_count+1)
    redis.call('EXPIRE',KEYS[6],120)
  end
end
redis.call('HSET',KEYS[2],'halted',0)
return {1,'admitted',day,held+spent+amount}
