{
  lib,
  runCommand,
  python3,
  caddy,
  zizmor,
  site,
}:

let
  ageAt = dateStr: import ./age.nix { inherit lib dateStr; };

  # Nix's `lastModifiedDate` uses YYYYMMDDHHMMSS. age.nix computes age from that string,
  # and Python checks the expected numbers below so failures read as plain sentences.
  birthdayBoundaries = [
    {
      label = "23:59:59 on 2026-04-30 (last second before May 1 reference birthday)";
      expected = 23;
      actual = ageAt "20260430235959";
    }
    {
      label = "00:00:00 on 2026-05-01 (exact start of May 1 reference birthday)";
      expected = 24;
      actual = ageAt "20260501000000";
    }
  ];

  # A second, independent copy of the site built from tests/fixtures/ (with sample posts)
  # so tests can verify real blog behavior without putting test posts in nat's real blog.
  fixtureSite = site.override {
    contentDir = ../tests/fixtures;
    lastModifiedDate = "20260501000000";
  };

  pythonWithTestDeps = python3.withPackages (ps: [
    ps.beautifulsoup4
    ps.markdown-it-py
  ]);
in
{
  site =
    runCommand "check-site"
      {
        nativeBuildInputs = [ pythonWithTestDeps ];
      }
      ''
        python3 ${../tests/check-site.py} \
          --config ${../hugo.toml} \
          --contact ${../content/contact.md} \
          --site ${site} \
          --age ${toString site.age} \
          --fixture ${fixtureSite} \
          --fixture-age ${toString fixtureSite.age} \
          --age-cases ${builtins.toFile "age-cases.json" (builtins.toJSON birthdayBoundaries)}
        touch "$out"
      '';

  caddy =
    runCommand "check-caddy"
      {
        nativeBuildInputs = [
          caddy
          python3
        ];
      }
      ''
        python3 ${../tests/check-caddy.py} ${../Caddyfile}
        touch "$out"
      '';

  zizmor = runCommand "check-zizmor" { nativeBuildInputs = [ zizmor ]; } ''
    zizmor --offline --strict-collection ${../.github}/workflows/* ${../.github}/dependabot.yml
    touch "$out"
  '';
}
