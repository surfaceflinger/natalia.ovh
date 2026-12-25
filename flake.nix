{
  description = "natalia.ovh static site";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    treefmt-nix = {
      url = "github:numtide/treefmt-nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      treefmt-nix,
      ...
    }:
    let
      systems = nixpkgs.lib.systems.flakeExposed;
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f system nixpkgs.legacyPackages.${system});
      treefmtEval = forAllSystems (_: pkgs: treefmt-nix.lib.evalModule pkgs ./nix/treefmt.nix);
    in
    {
      packages = forAllSystems (
        _: pkgs:
        let
          default = pkgs.callPackage ./nix/package.nix { inherit (self) lastModifiedDate; };
        in
        {
          inherit default;
          preview = pkgs.callPackage ./nix/preview.nix { site = default; };
        }
      );

      devShells = forAllSystems (
        system: pkgs: {
          default = pkgs.mkShell {
            packages = [
              pkgs.hugo
              pkgs.dart-sass
              self.packages.${system}.preview
              self.formatter.${system}
            ];
          };
        }
      );

      formatter = forAllSystems (system: _: treefmtEval.${system}.config.build.wrapper);

      checks = forAllSystems (
        system: pkgs: {
          inherit (self.packages.${system}) preview;
          inherit (pkgs.callPackage ./nix/checks.nix { site = self.packages.${system}.default; })
            site
            caddy
            zizmor
            ;
          formatting = treefmtEval.${system}.config.build.check self;
        }
      );
    };
}
