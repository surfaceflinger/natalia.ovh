{ lib, dateStr }:
let
  year = lib.toIntBase10 (builtins.substring 0 4 dateStr);
  monthDay = builtins.substring 4 4 dateStr;
in
year - 2002 - (if monthDay < "0501" then 1 else 0)
