module fsm(input logic clk, en);
  logic hi = 1'b0;
  logic lo = 1'b0;
  always_ff @(posedge clk) begin
    if (en) begin
      hi <= !hi && lo;
      lo <= !hi && !lo;
    end
  end
  as_on: assume property (@(posedge clk) en);
  as_late: assume property (@(posedge clk) !hi);
  cp_10: cover property (@(posedge clk) hi && !lo);
  cp_01: cover property (@(posedge clk) !hi && lo);
endmodule
