{
  lib,
  librsvg,
  writeShellApplication,
  iconSizes,
}:

writeShellApplication {
  name = "render-images";
  runtimeInputs = [ librsvg ];
  text = ''
    cd "$1"
    rsvg-convert -w 184 -h 176 < bow.svg > bow.png
    rsvg-convert -w 24 -h 15 < trim.svg > trim.png
    for size in 64 ${lib.concatMapStringsSep " " toString iconSizes}; do
      rsvg-convert -w "$size" -h "$size" < bow.svg > "icon-$size.png"
    done
  '';
}
