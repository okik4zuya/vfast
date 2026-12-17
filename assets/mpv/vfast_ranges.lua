-- vfast_ranges.lua - status badge + "Simulate result" for the Cut panel.
--
-- Python (widgets/mpv_embed.py) sends ONE message:
--   script-message vfast-state '{"rev":N,"segs":[[s,e,"keep"|"fast"],...],"total":T,"factor":3,"audio":"mute","sim":false}'
-- `segs` is core.cut.plan_segments' output (the very plan the render uses). Anything not covered by a
-- segment is REMOVED; this script never recomputes ranges. With no segs it does nothing.
--
--   badge (always, when segs exist): REMOVED / SPEED-UP x3[, MUTED] drawn inside the video; normal = nothing.
--   simulate (sim=true): skips removed stretches during playback, plays "fast" at the factor
--   (muted unless audio=="keep"), and restores the user's own speed/mute when leaving.
-- Status is also published as user-data/vfast/status (removed|fast|normal) and the applied message
-- number as user-data/vfast/rev (the Python side waits for it as an acknowledgement).

local utils = require 'mp.utils'

local EPS = 0.001
local st = { segs = {}, total = 0, factor = 3, audio = "mute", sim = false, active = false }
local applied_speed, applied_mute = nil, nil   -- what to restore; nil = we changed nothing
local status = "normal"
local rendered = nil
local last_pos = nil
local pending_to, pending_until = nil, 0
local jump_timer = nil

-- ASS override tags are written with "@" (a literal backslash is easily mangled by tooling)
local function ass(text) return (text:gsub("@", string.char(92))) end

local overlay = mp.create_osd_overlay("ass-events")

local function classify(t)
  if not st.active then return "keep", nil end
  local tt = t + EPS
  local segs = st.segs
  for i = 1, #segs do
    local s = segs[i]
    if tt < s[1] then return "removed", s[1] end
    if tt < s[2] then return s[3], nil end
  end
  local last = segs[#segs]
  if last[2] >= st.total - 0.05 then return "keep", nil end   -- end of file: nothing removed after it
  return "removed", st.total
end

local function render()
  -- Coordinates follow the real OSD size (an embedded preview is small, and vertical videos are narrow);
  -- a fixed 1280x720 space would stretch the text. The tags sit bottom-right / bottom-left, above the OSC
  -- bar: the top-left corner belongs to mpv's own clock (--osd-level=3).
  local w, h = mp.get_osd_size()
  if not w or w < 1 or not h or h < 1 then w, h = 1280, 720 end
  local key = table.concat({ status, tostring(st.sim and st.active), st.factor, st.audio, w, h }, "|")
  if key == rendered then return end
  rendered = key
  overlay.res_x, overlay.res_y = w, h
  local fs = math.max(12, math.floor(h * 0.06 + 0.5))
  local fs2 = math.max(10, math.floor(h * 0.04 + 0.5))
  local m = math.max(6, math.floor(h * 0.03 + 0.5))
  local y = h - math.max(34, math.floor(h * 0.13 + 0.5))
  local lines = {}
  if status == "removed" then
    lines[#lines + 1] = ass(string.format("{@an3@pos(%d,%d)@b1@fs%d@bord%d@shad0@1c&H4444EF&@3c&H000000&}REMOVED",
      w - m, y, fs, math.max(1, math.floor(fs / 12))))
  elseif status == "fast" then
    local text = string.format("SPEED-UP x%g", st.factor)
    if st.audio ~= "keep" then text = text .. ", MUTED" end
    lines[#lines + 1] = ass(string.format("{@an3@pos(%d,%d)@b1@fs%d@bord%d@shad0@1c&H5EC522&@3c&H000000&}",
      w - m, y, fs, math.max(1, math.floor(fs / 12)))) .. text
  end
  if st.sim and st.active then
    lines[#lines + 1] = ass(string.format("{@an1@pos(%d,%d)@b1@fs%d@bord%d@shad0@1c&HFFFFFF&@3c&H000000&}FINAL PREVIEW",
      m, y, fs2, math.max(1, math.floor(fs2 / 12))))
  end
  if #lines == 0 then
    overlay:remove()
  else
    overlay.data = table.concat(lines, string.char(10))
    overlay:update()
  end
end

local function set_status(kind)
  local s = (kind == "keep") and "normal" or kind
  if s ~= status then
    status = s
    pcall(mp.set_property, "user-data/vfast/status", status)
  end
  render()
end

local function restore()
  if applied_speed ~= nil then
    mp.set_property_number("speed", applied_speed)
    applied_speed = nil
  end
  if applied_mute ~= nil then
    mp.set_property_bool("mute", applied_mute)
    applied_mute = nil
  end
end

local function enter_fast()
  if applied_speed == nil then
    applied_speed = mp.get_property_number("speed", 1)
    mp.set_property_number("speed", st.factor)
  end
  if st.audio ~= "keep" and applied_mute == nil and not mp.get_property_bool("mute", false) then
    applied_mute = false
    mp.set_property_bool("mute", true)
  end
end

local function kill_timer()
  if jump_timer then jump_timer:kill(); jump_timer = nil end
end

local function jump(to)
  pending_to, pending_until = to, mp.get_time() + 0.6
  mp.commandv("seek", string.format("%.4f", to), "absolute+exact")
end

local function on_pos(_, pos)
  if pos == nil then return end
  local kind, gap_end = classify(pos)
  set_status(kind)
  local prev = last_pos
  last_pos = pos
  if not st.sim or not st.active then
    restore()
    return
  end
  if kind == "fast" then enter_fast() else restore() end
  if kind ~= "removed" then
    kill_timer()
    return
  end
  if mp.get_property_bool("pause", false) then return end   -- scrubbing/inspecting: stay (jump on resume)
  if pending_to ~= nil then
    if mp.get_time() < pending_until and pos < pending_to - EPS then return end   -- our seek is still landing
    pending_to = nil
  end
  local speed = mp.get_property_number("speed", 1)
  if prev ~= nil and pos >= prev and (pos - prev) <= 0.6 * math.max(1, speed) + 0.1 then
    kill_timer()
    jump(gap_end)           -- playback ran into a removed stretch: skip it at once
  elseif jump_timer == nil then
    -- arrived by a seek (maybe followed by a pause a moment later): wait, then decide
    jump_timer = mp.add_timeout(0.15, function()
      jump_timer = nil
      local p = mp.get_property_number("time-pos")
      if p and st.sim and not mp.get_property_bool("pause", false) then
        local k, e = classify(p)
        if k == "removed" then jump(e) end
      end
    end)
  end
end

pcall(mp.set_property, "user-data/vfast/status", status)
mp.observe_property("time-pos", "number", on_pos)
for _, prop in ipairs({ "osd-width", "osd-height" }) do
  mp.observe_property(prop, "number", function() render() end)
end

mp.observe_property("pause", "bool", function(_, paused)
  if paused == false and st.sim and st.active then
    local p = mp.get_property_number("time-pos")
    if p then
      local k, e = classify(p)
      if k == "removed" then kill_timer(); jump(e) end
    end
  end
end)

mp.register_script_message("vfast-state", function(json)
  local t = utils.parse_json(json)
  if type(t) ~= "table" then return end
  restore()
  kill_timer()
  pending_to, last_pos = nil, nil
  st.segs = t.segs or {}
  st.total = tonumber(t.total) or 0
  st.factor = tonumber(t.factor) or 3
  st.audio = (t.audio == "keep") and "keep" or "mute"
  st.sim = (t.sim == true)
  st.active = #st.segs > 0
  rendered = nil
  local pos = mp.get_property_number("time-pos")
  if pos then on_pos(nil, pos) else set_status("keep") end
  pcall(mp.set_property, "user-data/vfast/status", status)   -- always publish, even when unchanged
  pcall(mp.set_property_native, "user-data/vfast/rev", tonumber(t.rev) or 0)
end)

mp.register_event("shutdown", function() restore() end)
