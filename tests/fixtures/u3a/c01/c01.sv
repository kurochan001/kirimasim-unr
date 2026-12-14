module c01(input logic clk, en);
  logic [1:0] st = 2'd0;
  logic a = 1'b0, b = 1'b0, n = 1'b0, d = 1'b0;
  always_ff @(posedge clk) begin
    if (en) begin
      if (st == 2'd3) n <= 1'b1;
    end
    a <= en; b <= !en;
    case (st)
      2'd0: st <= 2'd1;
      2'd1: st <= 2'd2;
      2'd2: st <= 2'd0;
      default: d <= 1'b1;
    endcase
  end
endmodule
