module fsm(input logic clk, en);
  logic hi = 1'b0;
  logic lo = 1'b0;
  always_ff @(posedge clk) begin
    if (en) begin
      hi <= !hi && lo;
      lo <= !hi && !lo;
    end
  end
  ap_never_10: assert property (@(posedge clk) !(hi && !lo));
  cp_10: cover property (@(posedge clk) hi && !lo);
  cp_11: cover property (@(posedge clk) hi && lo);
endmodule
