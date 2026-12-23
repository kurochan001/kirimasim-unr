// Issue #2: covers and assumptions in generate blocks. n counts 0, 1, 2 and stays, so counts[3].cp and extra.cp
// are unreachable. The cover of each turn of the loop has the same line and column.
module dut (input logic clk, input logic rst_n, input logic step, input logic hold);
  logic [1:0] n;
  logic at_start = 1'b1;
  always_ff @(posedge clk) at_start <= 1'b0;
  always_ff @(posedge clk)
    if (!rst_n) n <= 2'd0;
    else if (step && !hold && n != 2'd2) n <= n + 2'd1;
  as_reset: assume property (@(posedge clk) !at_start || !rst_n);
  cp_one: cover property (@(posedge clk) !at_start && n == 2'd1);
  for (genvar k = 2; k < 4; k++) begin : counts
    cp: cover property (@(posedge clk) !at_start && n == 2'(k));
    ap: assert property (@(posedge clk) at_start || n != 2'd3);
    as_hold: assume property (@(posedge clk) !hold || step);
  end
  if (1) begin : extra
    cp: cover property (@(posedge clk) !at_start && n == 2'd3 && hold);
  end
endmodule
