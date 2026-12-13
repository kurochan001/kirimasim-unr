module fsm(input logic clk, en);
  logic hi = 1'b0;
  logic lo = 1'b0;
  always_ff @(posedge clk) begin
    if (en) begin
      hi <= 1'bx;
      lo <= !hi && !lo;
    end
  end
  cp_10: cover property (@(posedge clk) hi && !lo);
endmodule
