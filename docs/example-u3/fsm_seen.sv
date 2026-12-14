module fsm_seen(input logic clk, en);
  logic hi = 1'b0;
  logic lo = 1'b0;
  logic seen10 = 1'b0;
  logic seen11 = 1'b0;

  always_ff @(posedge clk) begin
    if (en) begin
      hi <= !hi && lo;
      lo <= !hi && !lo;
    end
    if (hi && !lo) seen10 <= 1'b1;
    if (hi && lo) seen11 <= 1'b1;
  end
endmodule
