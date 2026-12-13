module fsm(input logic clk, en);
  logic hi;
  logic lo;
  always_ff @(posedge clk) begin
    if (en) begin
      hi <= !hi && lo;
      lo <= !hi && !lo;
    end
  end
  cp_10: cover property (@(posedge clk) hi && !lo);
  cp_11: cover property (@(posedge clk) hi && lo);
endmodule
