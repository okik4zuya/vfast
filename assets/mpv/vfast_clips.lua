-- vfast_clips.lua - the player of vfast Editor: speed per clip, and the clock of the finished video.
--
-- mpv plays the clips one after another at 1x (an EDL). Python (editor/clip_embed.py) sends ONE message:
--   script-message vfast-state '{"rev":N,"segs":[[start,end,speed,final start,mute,gain],...],"length":T,"audio":"mute"|"keep","fade":F}'
-- start / end are player seconds, "final start" is where the clip begins in the finished video, "length" how long that is.
-- "mute" is only there (true) for a clip without its own sound, "gain" (dB) only for a clip that is louder or quieter: that is mpv's
-- "volume-gain", which nobody else uses, so the user's own volume stays as it is.
-- user-data/vfast/muting is true while the sound is off because of a clip, and not because of the user (editor/music_player.py asks).
-- "fade" (s) is only there when the finished video comes in at its start and goes out at its end: the sound of the clips follows here,
-- the picture does it by its filters.
-- While a clip with a speed plays, the player runs at that speed (above 1x without sound unless audio is "keep"); the user's own
-- speed and mute come back after it. Sound is prepared ahead at the fast speed, and runs seconds ahead when the picture cannot
-- keep up (8x under a blur: 10 s). mpv would then rush the picture after it, so where the speed goes down the player seeks:
-- both start again together, at the cost of 0.2-0.7 s. The message number is published as user-data/vfast/rev once it is applied.

local utils = require 'mp.utils'

local EPS = 0.001
local st = { segs = {}, length = 0, audio = "mute", fade = 0 }
local applied, user_speed, user_mute = nil, nil, nil   -- the speed we set and what to restore; nil = we changed nothing
local gained = 0
local shown = nil
local fresh = true      -- after a seek or a new row: sound and picture are together already
local landed = nil      -- the clip start we went back to; the frame there may lie a few ms before it
local overlay = mp.create_osd_overlay("ass-events")

-- ASS override tags are written with "@" (a literal backslash is easily mangled by tooling)
local function ass(text) return (text:gsub("@", string.char(92))) end

local function clip_at(t)
  local lo, hi = 1, #st.segs
  while lo < hi do
    local mid = math.floor((lo + hi + 1) / 2)
    if t + EPS >= st.segs[mid][1] then lo = mid else hi = mid - 1 end
  end
  return st.segs[lo]
end

local function own_speed()
  if applied ~= nil then
    mp.set_property_number("speed", user_speed)
    applied, user_speed = nil, nil
  end
end

local function own_sound()
  if user_mute ~= nil then
    mp.set_property_bool("mute", user_mute)
    user_mute = nil
    pcall(mp.set_property_native, "user-data/vfast/muting", false)
  end
end

local function gain(db)
  if db ~= gained then
    gained = db
    mp.set_property_number("volume-gain", db)
  end
end

local function restore()
  own_speed()
  own_sound()
  gain(0)
end

local function silent(seg)
  return seg[5] == true or (seg[3] > 1 and st.audio ~= "keep")
end

local function final(t, seg)
  return math.min(seg[4] + math.max(t - seg[1], 0) / seg[3], st.length)
end

-- dB of the fade at the start and the end of the finished video
local function faded(now)
  if st.fade <= 0 then return 0 end
  local part = math.min(now / st.fade, (st.length - now) / st.fade, 1)
  if part >= 1 then return 0 end
  return math.floor(200 * math.log(math.max(part, 0.001)) / math.log(10) + 0.5) / 10
end

local function clock(t)
  local d = math.floor(math.max(t, 0) * 10 + 0.5)
  local s = math.floor(d / 10)
  local text = string.format("%02d.%d", s % 60, d % 10)
  local m = math.floor(s / 60)
  if m >= 60 then return string.format("%d:%02d:%s", math.floor(m / 60), m % 60, text) end
  return string.format("%d:%s", m, text)
end

local function draw(t, seg)
  local w, h = mp.get_osd_size()
  if not w or w < 1 or not h or h < 1 then return end
  local lines = {}
  if seg then
    local now = final(t, seg)
    local fs = math.max(12, math.floor(h * 0.045 + 0.5))
    local head = "@bord" .. math.max(2, math.floor(fs / 9)) .. "@shad0@1c&HFFFFFF&@3c&H000000&}"
    lines[1] = ass(string.format("{@an7@pos(%d,%d)@fs%d", 8, 6, fs) .. head) .. clock(now) .. " / " .. clock(st.length)
    if seg[3] ~= 1 or silent(seg) then
      local note = seg[3] ~= 1 and string.format("%gx", seg[3]) or ""
      if silent(seg) then note = note .. (note ~= "" and ", " or "") .. "no sound" end
      lines[2] = ass(string.format("{@an9@pos(%d,%d)@b1@fs%d", w - 8, 6, fs) .. head) .. note
    end
  end
  local text = table.concat(lines, string.char(10))
  local key = w .. "x" .. h .. text
  if key == shown then return end
  shown = key
  if #lines == 0 then
    overlay:remove()
  else
    overlay.res_x, overlay.res_y, overlay.data = w, h, text
    overlay:update()
  end
end

local function on_pos(_, t, edited)
  if landed and t and math.abs(t - landed) > 0.02 then landed = nil end
  local seg = t and clip_at(landed or t) or nil
  draw(t, seg)
  if t == nil then return end
  if not seg then
    restore()
    return
  end
  local slower = applied ~= nil and seg[3] < applied
  if seg[3] == 1 then
    own_speed()
  elseif applied ~= seg[3] then
    if applied == nil then user_speed = mp.get_property_number("speed", 1) end
    applied = seg[3]
    mp.set_property_number("speed", applied)
  end
  gain((tonumber(seg[6]) or 0) + faded(final(t, seg)))
  if not silent(seg) then
    own_sound()
  elseif user_mute == nil and not mp.get_property_bool("mute", false) then
    user_mute = false
    pcall(mp.set_property_native, "user-data/vfast/muting", true)
    mp.set_property_bool("mute", true)
  end
  local seeking = mp.get_property_bool("seeking", false)
  if slower and not fresh and not seeking and mp.get_property_native("current-tracks/audio") then
    if not edited then landed = seg[1] end            -- edited: the speed of the clip that is playing was changed
    mp.commandv("seek", string.format("%.6f", edited and t or seg[1]), "absolute+exact")
  end
  if not seeking then fresh = false end
end

local function again(edited)
  on_pos(nil, mp.get_property_number("time-pos"), edited == true)
end

mp.observe_property("time-pos", "number", on_pos)
for _, prop in ipairs({ "osd-width", "osd-height" }) do
  mp.observe_property(prop, "number", again)
end

mp.register_script_message("vfast-state", function(json)
  local t = utils.parse_json(json)
  if type(t) ~= "table" then return end
  st.segs, st.length, st.fade = t.segs or {}, tonumber(t.length) or 0, tonumber(t.fade) or 0
  if t.audio ~= st.audio then restore() end
  st.audio = (t.audio == "keep") and "keep" or "mute"
  again(true)
  pcall(mp.set_property_native, "user-data/vfast/rev", tonumber(t.rev) or 0)
end)

for _, event in ipairs({ "seek", "start-file" }) do
  mp.register_event(event, function() fresh, landed = true, event == "seek" and landed or nil end)
end
mp.register_event("shutdown", restore)
