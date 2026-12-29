{
  description = "Auto Report Screenshoter using Python";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      devShells = forAllSystems (
        pkgs:
        let
          python = pkgs.python313; # change the Python version here
        in
        {
          default = pkgs.mkShell {
            packages = [
              python
              pkgs.uv
              pkgs.ruff
              pkgs.chromium
            ];

            env = {
              # Make uv use the Nix Python instead of downloading one
              UV_PYTHON = "${python}/bin/python";
              UV_PYTHON_DOWNLOADS = "never";
              CHROMIUM_EXECUTABLE_PATH = "${pkgs.chromium}/bin/chromium";
            }
            // pkgs.lib.optionalAttrs pkgs.stdenv.isLinux {
              # Lets prebuilt wheels (numpy etc.) find system libraries
              LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
                pkgs.stdenv.cc.cc.lib
                pkgs.zlib
              ];
            };

            shellHook = ''
              unset PYTHONPATH
              [ -d .venv ] || uv venv
              source .venv/bin/activate
            '';
          };
        }
      );
    };
}
