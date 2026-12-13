-- wallet, reservation, original request (same hash slot)
local epoch, owner, cost, halt = ARGV[1], ARGV[2], tonumber(ARGV[3]), ARGV[4]
if redis.call('HGET',KEYS[1],'epoch') ~= epoch
  or redis.call('HGET',KEYS[2],'epoch') ~= epoch
  or redis.call('HGET',KEYS[2],'owner') ~= owner
  or redis.call('HGET',KEYS[2],'request') ~= KEYS[3] then return {0,'settlement_unavailable'} end
local state = redis.call('HGET',KEYS[2],'state')
if state == 'settled' then return {1,'already_settled'} end
if state ~= 'held' and state ~= 'unknown' then return {0,'settlement_unavailable'} end
local prefix = 'd:'..redis.call('HGET',KEYS[2],'day')..':'
local keep_halted = redis.call('HGET',KEYS[1],'halted') == '1' or halt == '1'
redis.call('HSET',KEYS[1],'halted',1)
if cost < 0 then
  if state ~= 'unknown' then redis.call('HINCRBY',KEYS[1],prefix..'unknown',1) end
  redis.call('HSET',KEYS[2],'state','unknown')
  if not keep_halted then redis.call('HSET',KEYS[1],'halted',0) end
  return {1,'unknown_retained'}
end
local amount = tonumber(redis.call('HGET',KEYS[2],'amount'))
if cost > amount then keep_halted = true end
redis.call('HSET',KEYS[2],'state','settling')
redis.call('HINCRBY',KEYS[1],prefix..'held',-amount)
redis.call('HINCRBY',KEYS[1],prefix..'spent',cost)
redis.call('HINCRBY',KEYS[1],prefix..'pending',-1)
if state == 'unknown' then redis.call('HINCRBY',KEYS[1],prefix..'unknown',-1) end
if redis.call('HGET',KEYS[3],'owner') == owner then redis.call('HINCRBY',KEYS[3],'charge',cost-amount) end
redis.call('HSET',KEYS[2],'state','settled','cost',cost)
redis.call('EXPIRE',KEYS[2],2678400)
if not keep_halted then redis.call('HSET',KEYS[1],'halted',0) end
return {1,cost > amount and 'usage_overrun_halted' or 'reconciled'}
