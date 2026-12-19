// CPU-only. Link the patched production functions with function-level linking.
#include "serve/prefix_export.h"
#include "models/h3/pipeline/inpaint.cpp"
#include <iostream>
#include <numeric>
int main() {
  using namespace h3;
  for (const int t : {32, 37}) {
    std::vector<float> x(24 * t * 640);
    std::iota(x.begin(), x.end(), 0.f);
    h3_outputs out{};
    out.latent = x.data();
    out.latent_floats = x.size();
    h3_output_spec spec{24.f, 24, t, 32, 20, "h3"};
    cli::export_tail("test", out, spec);
    {
      Safetensors file("test.tail.safetensors");
      const auto tail = read_as<float>(file,"video");
      if (tail.size() != 24*7*640) return 1;
      for (int c=0;c<24;++c)
        if (!std::equal(tail.begin()+c*7*640,tail.begin()+(c+1)*7*640,x.begin()+((c+1)*t-7)*640)) return 2;
    }
    model::Options opts;
    opts.canvas = t==32 ? "100.safetensors" : "124.safetensors";
    h3_inputs in{};
    in.width=320;
    in.height=512;
    in.frames=t==32 ? 100 : 124;
    auto canvas = models::h3::read_latent_canvas(opts,in);
    if (canvas.encoded.mask.size()!=x.size()) return 3;
    for (std::size_t i=0;i<x.size();i++)
      if (canvas.encoded.mask[i] != (i%(640*t) < 1280 ? 0.f : 1.f)) return 4;
    std::cout << t << " ok\n";
  }
}
