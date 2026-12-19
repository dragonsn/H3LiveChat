// CPU test. Compile against the patched native tree, without loading an engine.
#include "serve/latent_tail.h"
#include "models/h3/pipeline/inpaint.cpp"
#include <iostream>
#include <numeric>

int main() {
  using namespace h3;
  model::Options opts;
  opts.canvas = "handoff-test.safetensors";
  for (const int t : {32, 37}) {
    std::vector<float> x(24 * t * 32 * 20);
    std::iota(x.begin(), x.end(), 0.f);
    h3_outputs out{};
    out.latent = x.data();
    out.latent_floats = x.size();
    h3_output_spec spec{24.f, 24, t, 32, 20, "h3"};
    cli::serve_detail::write_tail(opts.canvas, out, spec);
    h3_inputs in{};
    in.width = 320;
    in.height = 512;
    for (const int frames : {100, 124}) {
      in.frames = frames;
      auto state = models::h3::read_latent_canvas(opts, in);
      auto& tail = state.encoded;
      if (!state.is_tail || state.frames != (frames == 100 ? 107 : 124) ||
          tail.t != 2 || tail.h != 32 || tail.w != 20 || tail.latent.size() != 30720) return 1;
      for (int c = 0; c < 24; ++c)
        for (int i = 0; i < 1280; ++i)
          if (tail.latent[c * 1280 + i] != x[((c + 1) * t - 2) * 640 + i]) return 2;
      std::cout << "T=" << t << " -> " << state.frames << " matched 30720 values\n";
    }
    in.width = 512;
    try { models::h3::read_latent_canvas(opts, in); return 3; }
    catch (const engine::ValidationError&) {}
    x.back() = std::numeric_limits<float>::infinity();
    try { cli::serve_detail::write_tail(opts.canvas, out, spec); return 4; }
    catch (const std::runtime_error&) {}
  }
}
