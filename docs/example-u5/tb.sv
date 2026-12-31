module tb;
  logic clk = 0, en, q;
  pulse dut(.*);

  covergroup observations with function sample(input logic enable, a, b);
    option.per_instance = 1;
    gated: coverpoint a iff (enable) {
      option.at_least = 2;
      bins low = {0};
      bins high = {1};
    }
    inverse: coverpoint b {
      bins low = {0};
      bins high = {1};
    }
    pairs: cross gated, inverse;
  endgroup

  observations seen;
  logic [3:0] stimulus;
  int edges;
  initial begin
    seen = new;
    edges = 4;
    stimulus = $test$plusargs("twice") ? 4'b1111 : $test$plusargs("once") ? 4'b1100 : 4'b0000;
    void'($value$plusargs("stim=%b", stimulus));
    void'($value$plusargs("edges=%d", edges));
    if (edges < 0 || edges > 4) $fatal(1, "expected 0 to 4 edges");
    for (int i = 0; i < edges; i++) begin
      en = stimulus[3-i];
      #5;
      seen.sample(en, q, !q);
      clk = 1;
      #5 clk = 0;
    end
    $finish;
  end
endmodule
